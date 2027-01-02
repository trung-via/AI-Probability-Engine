"""Opt-in archived ISD FM-15 source encoding inspection, never forecast labels.

M00 and 00 differ in the original METAR; numeric ISD TMP may erase that
difference. This reader describes report semantics, not latent air temperature
or as-of availability. It never routes data into an evaluator.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException
from hashlib import sha256
import csv
import io
import re

from .core import fingerprint
from .historical_evidence import _local_bytes, _digest, _json
from .source_registry_v1 import registry, verify_snapshot

SCHEMA = "APE.ISDSourceQualityView.v1"
MANIFEST = "APE.ISDSourceQualityManifest.v1"
MAX_RAW = 16 * 1024 * 1024
FIELDS = {"STATION", "DATE", "SOURCE", "LATITUDE", "LONGITUDE", "REPORT_TYPE", "TMP", "REM"}
TRANSFORMS = ("TMP_NUMERIC_REPORT", "REM_RAW_SIGN_PROXY")
NOTICE = ("Chỉ mô tả cách mã hóa bản tin FM-15. M00 là dấu âm của giá trị "
          "trước khi làm tròn theo quy ước METAR; 00 vẫn có thể bằng 0 hoặc "
          "dương nhỏ. Không xác minh nhiệt độ vật lý, cùng cảm biến, hay "
          "thời điểm công bố; không dùng làm nhãn hoặc dự báo.")

def _fields(value, names):
    if type(value) is not dict or set(value) != set(names.split()):
        raise ValueError("unexpected source-quality fields")

def _decimal(value, maximum):
    if type(value) is not str or not re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{1,9})?", value):
        raise ValueError("invalid coordinate")
    number = Decimal(value)
    if not -maximum <= number <= maximum:
        raise ValueError("coordinate out of range")
    return number

def _date(value):
    if type(value) is not str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("exact date required")
    return date.fromisoformat(value)

def _stamp(value):
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|\+00:00)?", value):
        raise ValueError("exact UTC observation required")
    return datetime.fromisoformat(value.removesuffix("Z").removesuffix("+00:00"))

def _temp(value):
    if not re.fullmatch(r"[+-][0-9]{4},[15]", value):
        return None
    lexical = value.split(",")[0]
    return lexical if -932 <= int(lexical) <= 618 else None

# Recognizable WMO/NOAA report groups. This is an encoding witness, not a
# general METAR validator; unfamiliar local extensions remain unverified.
_WIND = re.compile(r"(?:[0-9]{3}|VRB|///)(?:P?[0-9]{2,3}|//)(?:G(?:P?[0-9]{2,3}|//))?(?:KT|MPS|KMH)")
_VIS_METRIC = re.compile(r"(?:[0-9]{4}(?:NDV)?|////)")
_VIS_MINIMUM = re.compile(r"[0-9]{4}(?:N|NE|E|SE|S|SW|W|NW)?")
_VIS_SM = re.compile(r"(?:[MP])?(?:[0-9]+|[0-9]+/[0-9]+)SM")
_RVR = re.compile(r"R[0-9]{2}[LCR]?/(?:[MP]?[0-9]{4}|////)(?:V[MP]?[0-9]{4})?(?:FT)?(?:/?[UDN])?")
_WEATHER = re.compile(r"(?:[+-]|VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS){1,3}")
_CLOUD = re.compile(r"(?:FEW|SCT|BKN|OVC)(?:[0-9]{3}|///)(?:CB|TCU|///)?|VV(?:[0-9]{3}|///)")
_PRESSURE = re.compile(r"[QA](?:[0-9]{4}|////)")

def _recognizable_prefix(groups):
    """Require observed wind then visibility, not a temperature-shaped word
    before observation groups or in a forecast/trend. Permit explicit missing
    fields and standard international/US variants without inventing values."""
    i=0; modifiers=set()
    while i<len(groups) and groups[i] in ("AUTO","COR"):
        if groups[i] in modifiers:return False
        modifiers.add(groups[i]);i+=1
    if i>=len(groups) or not _WIND.fullmatch(groups[i]):return False
    i+=1
    if i<len(groups) and re.fullmatch(r"[0-9]{3}V[0-9]{3}",groups[i]):i+=1
    if i>=len(groups):return False
    if groups[i]=="CAVOK":
        return i+1==len(groups)
    if _VIS_METRIC.fullmatch(groups[i]):
        prevailing=groups[i];i+=1
        # EU/ICAO minimum visibility group may omit compass direction.
        # Recognize at most one minimum, not an arbitrary numeric suffix.
        if (i<len(groups) and _VIS_MINIMUM.fullmatch(groups[i])
                and prevailing[:4].isdigit() and int(groups[i][:4])<=int(prevailing[:4])):i+=1
    elif _VIS_SM.fullmatch(groups[i]):
        i+=1
    elif (i+1<len(groups) and re.fullmatch(r"[0-9]+",groups[i])
          and re.fullmatch(r"[0-9]+/[0-9]+SM",groups[i+1])):
        i+=2
    else:return False
    # ICAO main-body order: runway visual range, weather, then cloud.
    while i<len(groups) and _RVR.fullmatch(groups[i]):i+=1
    while i<len(groups) and (_WEATHER.fullmatch(groups[i]) or groups[i] in ("TS","VCTS","VCSH","NSW","//")):i+=1
    while i<len(groups) and (_CLOUD.fullmatch(groups[i]) or groups[i] in ("SKC","CLR","NSC","NCD","//////","/////////")):i+=1
    return i==len(groups)

def inspect_metar_rem(rem, icao, stamp, lexical):
    """Return status, original token. Refuse uncertain or contradictory encoding."""
    if not rem:
        return "ABSENT_REM", None
    if len(rem) > 4096:
        return "REM_TOO_LONG", None
    m = re.fullmatch(r"MET([0-9]{3})([ -~]+)", rem)
    if not m:
        return "UNSUPPORTED_REM_FORMAT", None
    body = m[2]
    if int(m[1]) != len(body):
        return "LENGTH_MISMATCH", None
    if body.count("=") != 1 or not body.endswith("="):
        return "MESSAGE_BOUNDARY_UNVERIFIED", None
    words = body[:-1].split()
    if not words or words[0] != "METAR":
        return "NOT_ROUTINE_METAR", None
    i = 2 if len(words)>1 and words[1]=="COR" else 1
    if len(words) <= i+1 or words[i] != icao:
        return "STATION_MISMATCH", None
    if words[i+1] != stamp.strftime("%d%H%MZ"):
        return "TIMESTAMP_MISMATCH", None
    if words.count("METAR") != 1 or "SPECI" in words or "NIL" in words:
        return "MESSAGE_AMBIGUOUS", None
    rest = words[i+2:]
    # The air/dew group must be at the end of a recognizable observation
    # prefix, immediately before the observed pressure group. Trend/remarks
    # are NOT candidate main-body locations, even for malformed messages.
    stop = next((j for j,w in enumerate(rest) if _PRESSURE.fullmatch(w)
                 or w in ("RMK","TEMPO","BECMG","NOSIG","PROB30","PROB40")),len(rest))
    pattern = re.compile(r"(M?\d{2}|//)/(?:M?\d{2}|//|)")
    matches = [(j,pattern.fullmatch(w)) for j,w in enumerate(rest[:stop]) if pattern.fullmatch(w)]
    if not matches or len(matches)==1 and matches[0][1][1]=="//":
        return "AIR_TOKEN_ABSENT", None
    if len(matches) != 1:
        return "AIR_TOKEN_AMBIGUOUS", None
    index,match=matches[0]
    if stop==len(rest) or not _PRESSURE.fullmatch(rest[stop]) or index!=stop-1 or not _recognizable_prefix(rest[:index]):
        return "MAIN_BODY_UNVERIFIED", None
    token = match[1]
    if int(token.replace("M","-"))*10 != int(lexical) or token=="00" and lexical=="-0000":
        return "NUMERIC_TMP_CONFLICT", token
    return ("VERIFIED_M00" if token=="M00" else "VERIFIED_00" if token=="00" else "VERIFIED_NONZERO"), token

def _old(v):
    return ("PRECISION_UNVERIFIED" if v%10 else "AMBIGUOUS_ZERO" if v==0 else
            "REPORT_LE_ZERO" if v<0 else "REPORT_GT_ZERO")

def _new(state, token):
    if state=="VERIFIED_M00":
        return "REPORT_LE_ZERO"
    if state=="VERIFIED_00":
        return "AMBIGUOUS_ZERO"
    if state=="VERIFIED_NONZERO":
        return "REPORT_LE_ZERO" if token.startswith("M") else "REPORT_GT_ZERO"
    return "RAW_UNVERIFIED"

def source_semantics(manifest, transform):
    """Explicit same-byte, different-transformation binding for SourceRegistry."""
    station = manifest["station"]
    cohort = station["id"]+":"+manifest["first_date"]+":"+manifest["last_date"]
    return {"source_family": "SYNTHETIC_ISD_FORMAT" if manifest["scope"]=="SYNTHETIC_OFFLINE" else "NOAA_ISD",
            "dataset_id": "GLOBAL_HOURLY_"+str(manifest["archive_year"]),
            "cohort_id": cohort, "target_definition":"FM15_REPORT_ENCODING_NOT_PHYSICAL_EVENT",
            "units":"C", "timezone":"UTC", "revision_policy":"IMMUTABLE_PINNED_ARCHIVE",
            "availability_basis":"UNKNOWN_NOT_AS_OF", "frequency":"DAILY_00Z_NEAREST_15MIN",
            "transformation_id":transform}

def _validate(manifest, raw):
    _fields(manifest, "schema scope archive_year station first_date last_date source_records")
    if manifest["schema"]!=MANIFEST or manifest["scope"] not in ("SYNTHETIC_OFFLINE","PUBLIC_HISTORICAL_DESCRIPTIVE"):
        raise ValueError("unsupported source quality scope")
    year = manifest["archive_year"]
    if type(year) is not int or not 1900<=year<=9998:
        raise ValueError("invalid archive year")
    s = manifest["station"];_fields(s,"id icao latitude longitude")
    if type(s["id"]) is not str or not re.fullmatch(r"\d{11}",s["id"]) or type(s["icao"]) is not str or not re.fullmatch(r"[A-Z]{4}",s["icao"]):
        raise ValueError("invalid station")
    lat, lon = _decimal(s["latitude"],90), _decimal(s["longitude"],180)
    start,end = _date(manifest["first_date"]),_date(manifest["last_date"])
    if start.year!=year or end.year!=year or not 0<=(end-start).days<366:
        raise ValueError("same-year bounded dates required")
    if manifest["scope"]=="PUBLIC_HISTORICAL_DESCRIPTIVE" and end>=datetime.now(timezone.utc).date():
        raise ValueError("historical source dates must precede today UTC")
    records=manifest["source_records"]
    if type(records) is not list or len(records)!=2:
        raise ValueError("two explicit source transformations required")
    expected_url=("https://example.invalid/ape/synthetic" if manifest["scope"]=="SYNTHETIC_OFFLINE"
                  else f"https://noaa-global-hourly-pds.s3.amazonaws.com/{year}/{s['id']}.csv")
    for rec,transform in zip(records,TRANSFORMS):
        verify_snapshot(rec,raw)
        if (rec["semantics"]!=source_semantics(manifest,transform) or rec["source_url"]!=expected_url
                or rec["availability_verification"]!="UNKNOWN" or rec["published_at"] is not None
                or rec["availability_evidence_ref"] is not None or rec["retention"]!="ALLOWED"
                or rec["format"]!="CSV" or rec["adapter"]!=SCHEMA):
            raise ValueError("source metadata not bound to descriptive transformation")
    reg=registry(records)
    if reg["same_bytes_conflicting_semantics"] != [sha256(raw).hexdigest()] or reg["independence_verified"]:
        raise ValueError("source semantics not separated")
    return s,lat,lon,start,end

def project_source_quality(manifest, raw):
    if type(raw) is not bytes or not 0<len(raw)<=MAX_RAW:
        raise ValueError("bounded exact archive bytes required")
    s,lat,lon,start,end=_validate(manifest,raw)
    rows=defaultdict(list);counts=Counter();identity=[]
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
    header=reader.fieldnames
    if header is None or len(header)!=len(set(header)) or not FIELDS<=set(header):
        raise ValueError("unexpected ISD CSV header")
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError("malformed CSV row")
        stamp=_stamp(row["DATE"])
        target=stamp.replace(hour=0,minute=0,second=0)
        if stamp.hour==23:target+=timedelta(days=1)
        if not start<=target.date()<=end or abs((stamp-target).total_seconds())>900 or row["REPORT_TYPE"]!="FM-15":
            continue
        counts["near_fm15_rows"]+=1
        if row["STATION"]!=s["id"]:
            counts["station_reject"]+=1;continue
        try:
            if abs(_decimal(row["LATITUDE"],90)-lat)>Decimal(".05") or abs(_decimal(row["LONGITUDE"],180)-lon)>Decimal(".05"):
                raise ValueError("coordinate mismatch")
        except (ValueError,DecimalException):
            counts["coordinate_reject"]+=1;continue
        lexical=_temp(row["TMP"])
        if lexical is None:
            counts["tmp_or_qc_reject"]+=1;continue
        rows[target.date()].append((stamp,lexical,reader.line_num,row))
    for i in range((end-start).days+1):
        day=start+timedelta(days=i);target=datetime.combine(day,datetime.min.time())
        candidates=rows[day]
        if not candidates:
            counts["BOUNDARY_UNVERIFIED" if day==date(day.year,1,1) else "NONE"]+=1;continue
        stamp=min((r[0] for r in candidates),key=lambda t:(abs((t-target).total_seconds()),t))
        nearest=[r for r in candidates if r[0]==stamp]
        if day==date(day.year,1,1) and stamp!=target:
            counts["BOUNDARY_UNVERIFIED"]+=1;continue
        values={int(r[1]) for r in nearest}
        if len(values)!=1:
            counts["NUMERIC_CONFLICT"]+=1;continue
        counts["UNIQUE"]+=1
        value=next(iter(values));counts["numeric|"+_old(value)]+=1
        counts["reported|LE_ZERO" if value<=0 else "reported|GT_ZERO"]+=1
        results=[inspect_metar_rem(r[3]["REM"],s["icao"],stamp,r[1]) for r in nearest]
        status,token=results[0] if len(set(results))==1 else ("DUPLICATE_RAW_CONFLICT",None)
        counts["raw|"+status]+=1;counts["sign_aware|"+_new(status,token)]+=1
        identity.append([day.isoformat(),[r[2] for r in nearest],
            [fingerprint({k:r[3][k] for k in sorted(FIELDS)}) for r in nearest]])
    expected=(end-start).days+1
    if sum(counts[k] for k in ("UNIQUE","NONE","BOUNDARY_UNVERIFIED","NUMERIC_CONFLICT"))!=expected:
        raise ValueError("source coverage accounting mismatch")
    return {"schema":SCHEMA,"scope":manifest["scope"],"scope_vi":"CHỈ ĐỌC — chất lượng mã hóa nguồn FM-15 (nguồn khai báo, chưa xác thực)",
            "station":s,"window_utc":{"first_date":start.isoformat(),"last_date":end.isoformat(),"target":"00:00Z ±15 phút"},
            "expected":expected,"counts":dict(sorted(counts.items())),"raw_sha256":sha256(raw).hexdigest(),
            "source_records":[r["record_sha256"] for r in manifest["source_records"]],
            "selected_identity_sha256":fingerprint(identity),"same_bytes_different_semantics":True,
            "source_authenticated":False,"physical_truth_verified":False,"availability_verified":False,
            "probability":None,"new_job":False,"issuance_authorized":False,"limitations_vi":NOTICE}

def read_isd_source_quality(manifest_path, expected_manifest_sha256, raw_path):
    """Exact local manifest pin and source registry digest, no network or write."""
    mraw=_local_bytes(manifest_path,65536)
    if sha256(mraw).hexdigest()!=_digest(expected_manifest_sha256):
        raise ValueError("source quality manifest SHA mismatch")
    try:
        return project_source_quality(_json(mraw),_local_bytes(raw_path,MAX_RAW))
    except csv.Error as exc:
        raise ValueError("malformed ISD CSV") from exc
