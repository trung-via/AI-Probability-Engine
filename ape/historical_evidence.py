"""Offline historical evidence presentation. Pinned integrity is not provenance."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import os
import re
import stat

SCHEMA = "APE.HistoricalEvidenceBundle.v1"
ARMS = tuple(f"A{i}" for i in range(8))
DOMAINS = {
    "energy": r"[A-Za-z0-9_-]+:(?P<event_day>\d{4}-\d{2}-\d{2}):peakq90",
    "coastal": r"NOAA_COOPS:\d+:DAILY_MAX_GT_Q85:(?P<event_day>\d{4}-\d{2}-\d{2})",
    "DOL_vintage": r"DOL-ICSA-SA-(?P<event_day>\d{4}-\d{2}-\d{2}):(?:GT0|GE5PCT)",
    "rain": r"rain:(?P<event_day>\d{4}-\d{2}-\d{2})",
    "geomag": r"geomag:(?P<event_day>\d{4}-\d{2}-\d{2})",
}
ROW_KEYS = set(ARMS) | {
    "domain", "event_id", "site", "split", "source_version", "source_sha",
    "label_version_sha", "cutoff", "available_at", "label_mature_at", "y",
    "y_first", "y_revised", "decision", "reason", "availability_note", "extra",
}
RARE_ARMS = ("p_E", "p_A", "p_R", "p_B0", "p_B1", "p_D1", "p_D2", "p_B", "p_D")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _digest(value):
    _require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None,
             "invalid SHA256")
    return value


def _local_bytes(path, limit):
    raw = str(path)
    _require(not raw.startswith(("//", "\\\\")) and "://" not in raw, "local file required")
    p = Path(os.path.abspath(path))
    _require(not str(p).startswith(("//", "\\\\")), "network path refused")
    if os.name == "nt":
        import ctypes
        _require(ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) != 4, "network drive refused")
        for part in p.parts[1:]:
            _require(":" not in part and not re.fullmatch(
                r"(?i)(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part.rstrip(" .")),
                "device/stream refused")
    # Inspect each lexical ancestor without resolving through an untrusted link.
    # No reparse-point (including junction) traversal. Final open uses checked path.
    for node in [*reversed(p.parents), p]:
        info = node.lstat()
        _require(not stat.S_ISLNK(info.st_mode) and not (
            getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)),
            "symbolic link/reparse refused")
    _require(stat.S_ISREG(info.st_mode), "local regular file required")
    with p.open("rb") as f:
        b = f.read(limit+1)
    _require(len(b) <= limit, "file exceeds evidence reader limit")
    return b


def _unique_object(items):
    result = {}
    for k, v in items:
        _require(k not in result, "duplicate JSON field")
        result[k] = v
    return result


def _json(raw):
    def reject_constant(value):
        raise ValueError("nonfinite JSON constant")
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=reject_constant)


def _text(value, nullable=False):
    if nullable and value is None:
        return
    _require(isinstance(value, str) and bool(value.strip()) and len(value) <= 2048, "invalid text")


def _time(value, nullable=True):
    if nullable and value is None:
        return None
    _require(isinstance(value, str), "invalid timestamp")
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(t.tzinfo is not None and t.utcoffset() is not None, "timezone required")
    return t


def _prob(value):
    _require(value is None or (type(value) in (int, float) and 0 <= value <= 1 and math.isfinite(value)),
             "invalid probability")


def _label(value):
    _require(value is None or (type(value) is int and value in (0, 1)), "invalid label")


def _row(r, now):
    _require(isinstance(r, dict) and set(r) == ROW_KEYS, "invalid row schema")
    domain = r["domain"]
    _require(isinstance(domain, str) and domain in DOMAINS, "invalid domain")
    eid = r["event_id"]
    match = re.fullmatch(DOMAINS[domain], eid) if isinstance(eid, str) else None
    _require(match is not None, "wrong domain/ID")
    for k in ("site", "decision", "reason", "availability_note"):
        _text(r[k])
    if domain == "energy":
        _require(eid.split(":")[0] == r["site"], "wrong site/ID")
    if domain == "coastal":
        _require(eid.split(":")[1] == r["site"], "wrong site/ID")
    single_sites = {"DOL_vintage":"US", "rain":"Houston", "geomag":"planetary_K"}
    if domain in single_sites:
        _require(r["site"] == single_sites[domain], "wrong site/ID")
    _text(r["source_version"], nullable=True)
    for k in ("source_sha", "label_version_sha"):
        if r[k] is not None:
            _digest(r[k])
    _require(r["split"] == ("historical_provenance_only" if domain == "DOL_vintage" else "held"), "invalid split")
    event_day = datetime.strptime(match.group("event_day"), "%Y-%m-%d").date()
    _require(event_day <= now.date(), "future event ID")
    cutoff = _time(r["cutoff"])
    available = _time(r["available_at"])
    maturity = _time(r["label_mature_at"])
    for t in (cutoff, available, maturity):
        _require(t is None or t <= now, "future timestamp")
    _require(cutoff is None or cutoff.astimezone(timezone.utc).date() <= event_day, "cutoff after event day")
    _require(maturity is None or maturity.astimezone(timezone.utc).date() >= event_day, "maturity before event day")
    _require(maturity is None or cutoff is None or maturity >= cutoff, "maturity before cutoff")
    _require(available is None or (cutoff is not None and available <= cutoff), "future availability")
    # v1 legacy table has no independently verified publication status. A date alone is not proof.
    status = "UNKNOWN" if available is None else "PROXY"
    for k in ("y", "y_first", "y_revised"):
        _label(r[k])
    if domain != "DOL_vintage":
        _require(r["y_first"] is None and r["y_revised"] is None, "unexpected label revision pair")
    _require(isinstance(r["extra"], dict), "invalid supplemental object")
    p = {k:r[k] for k in ARMS}
    _require(all(p[k] is None for k in ("A2", "A6", "A7")), "unimplemented arm populated")
    if domain in ("rain", "geomag"):
        _require(all(v is None for v in p.values()), "rare domain common-arm forgery")
        p.update({k:r["extra"].get(k) for k in RARE_ARMS})
    if domain == "DOL_vintage":
        _require(all(v is None for v in p.values()) and cutoff is None and r["y"] is None, "provenance-only forecast")
    for v in p.values():
        _prob(v)
    _require(cutoff is not None or all(v is None for v in p.values()), "probability without cutoff")
    # The old source has no portable per-row uncertainty or alert threshold. Do not invent them.
    return {k:r[k] for k in ROW_KEYS if k not in set(ARMS)|{"extra"}} | {
        "availability_status":status, "label_status":"UNKNOWN" if r["y"] is None else "OBSERVED_HISTORICAL",
        "p":p, "p_before":p["A1"], "p_after":p["A3"], "uncertainty":None, "FN":None, "FP":None,
        "arm_status":{a:("UNAVAILABLE" if v is None else "HISTORICAL_REPORTED") for a,v in p.items()},
        "uncertainty_note":"No row-bound interval or alert threshold supplied by this schema",
    }


def _statistics(rows):
    out = {}
    for domain in sorted({r["domain"] for r in rows}):
        cohort = [r for r in rows if r["domain"] == domain]
        arms = {}
        for arm in sorted({a for r in cohort for a in r["p"]}):
            pairs = [(r["p"][arm], r["y"]) for r in cohort if r["p"][arm] is not None and r["y"] is not None]
            diagnostic = None
            if pairs:
                diagnostic = {"threshold":.5, "TP":sum(p>=.5 and y==1 for p,y in pairs),
                              "FN":sum(p<.5 and y==1 for p,y in pairs),
                              "FP":sum(p>=.5 and y==0 for p,y in pairs),
                              "TN":sum(p<.5 and y==0 for p,y in pairs)}
            arms[arm] = {"n":len(pairs), "brier":math.fsum((p-y)**2 for p,y in pairs)/len(pairs) if pairs else None,
                         "diagnostic_at_half_not_original_policy":diagnostic}
        # Arm-specific summaries use known labels; explicitly align candidate and A1 for paired descriptions.
        paired = {}
        for arm in ARMS:
            pairs = [(r["p"]["A1"],r["p"][arm],r["y"]) for r in cohort if
                     r["p"]["A1"] is not None and r["p"][arm] is not None and r["y"] is not None]
            paired[arm] = {"n":len(pairs), "mean_brier_delta_vs_A1":math.fsum(
                (candidate-y)**2-(base-y)**2 for base,candidate,y in pairs)/len(pairs) if pairs else None}
        # No pooled or comparative scientific inference.
        out[domain] = {
            "rows":len(cohort), "known_labels":sum(r["y"] is not None for r in cohort),
            "missing_labels":sum(r["y"] is None for r in cohort),
            "availability":dict(Counter(r["availability_status"] for r in cohort)),
            "changed_p":sum(r["p_before"] is not None and r["p_after"] is not None and
                            r["p_before"] != r["p_after"] for r in cohort),
            "arms":arms, "paired_descriptive_vs_A1":paired, "FN":None, "FP":None, "uncertainty":None,
            "score_scope":"Descriptive per-arm known-label subset; no pooling or comparative claim",
        }
    return out


def read_bundle(manifest_path, expected_manifest_sha256, table_path):
    """Read only explicit local manifest/table bytes, never trust a self-supplied pin."""
    expected = _digest(expected_manifest_sha256)
    manifest_bytes = _local_bytes(manifest_path, 65536)
    _require(sha256(manifest_bytes).hexdigest() == expected, "manifest SHA mismatch")
    m = _json(manifest_bytes)
    _require(isinstance(m, dict) and set(m) == {"schema", "table_sha256", "table_bytes", "domain_counts"},
             "invalid manifest schema")
    _require(m["schema"] == SCHEMA, "unsupported schema version")
    table_hash = _digest(m["table_sha256"])
    _require(type(m["table_bytes"]) is int and 0 < m["table_bytes"] <= 16*1024*1024, "invalid table size")
    counts = m["domain_counts"]
    _require(isinstance(counts, dict) and counts and set(counts) <= set(DOMAINS) and
             all(type(n) is int and n > 0 for n in counts.values()), "invalid domains/counts")
    table_bytes = _local_bytes(table_path, 16*1024*1024)
    _require(len(table_bytes) == m["table_bytes"] and sha256(table_bytes).hexdigest() == table_hash,
             "table SHA/size mismatch")
    raw_rows = _json(table_bytes)
    _require(isinstance(raw_rows, list) and len(raw_rows) == sum(counts.values()), "table row count mismatch")
    now = datetime.now(timezone.utc)
    rows = [_row(r, now) for r in raw_rows]
    _require(len({r["event_id"] for r in rows}) == len(rows), "duplicate event ID")
    _require(dict(Counter(r["domain"] for r in rows)) == counts, "domain count mismatch")
    return {"schema":SCHEMA, "status":"PINNED_HISTORICAL_ONLY_NOT_AUTHENTICATED",
            "manifest_sha256":expected, "table_sha256":table_hash,
            "statistics":_statistics(rows), "rows":rows}


def read_research_evidence_bundle(manifest_path, expected_manifest_sha256, table_path):
    """Explicit separate APE 2.0 bundle; legacy v1 format/reader unchanged."""
    from .research_evidence_v2 import read_research_evidence
    return read_research_evidence(manifest_path, expected_manifest_sha256, table_path)

# Explicit NEXT76 archive description only; never a native Tmax label or forecast.
KDEN_SOURCE = "https://www.ncei.noaa.gov/pub/data/asos-onemin/6406-2022/64060KDEN202205.dat"
KDEN_DESCRIPTION = "Tại KDEN, giá trị lớn nhất của trung bình trượt 5 phút tính từ số nguyên °F đã lưu trong 1.080 mốc là bao nhiêu?"
KDEN_PROBABILITY = "Xác suất vượt ngưỡng Tmax chuẩn là bao nhiêu?"


def read_kden_description(raw_path, expected_sha256):
    """Compute only NEXT76's fixed historical endpoints from pinned local bytes."""
    from datetime import timedelta
    from collections import defaultdict

    raw = _local_bytes(raw_path, 10 * 1024 * 1024)
    _require(sha256(raw).hexdigest() == _digest(expected_sha256), "raw SHA mismatch")
    start = datetime(2022, 5, 15, 12, tzinfo=timezone.utc)
    minute = timedelta(minutes=1)
    end = start + 1080 * minute
    rows = defaultdict(list)
    for line in raw.splitlines():
        s = line.decode("ascii")
        _require(len(s) == 112 and s[:13] == "03017KDEN DEN", "unexpected NEXT76 row layout/station")
        t = datetime.strptime(s[13:25], "%Y%m%d%H%M").replace(tzinfo=timezone(timedelta(hours=-7))).astimezone(timezone.utc)
        _require(t.strftime("%H%M") == s[25:29] and s[13:19] == "202205", "UTC/month mismatch")
        if start - 3 * minute <= t <= end:
            temp = s[92:97].strip()
            # Fixed dry-bulb field only: unrelated dew/precip missingness is not
            # a reason to exclude a temperature-identical minute.
            valid = re.fullmatch(r"[-+]?\d+", temp)
            rows[t].append(int(temp) if valid else None)
    values = {}
    statuses = Counter()
    for i in range(-3, 1081):
        t = start + i * minute
        r = rows[t]
        if not r:
            statuses["missing"] += 1
        elif None in r or len(set(r)) != 1:
            statuses["conflicting_or_invalid"] += 1
        else:
            values[t] = r[0]
            statuses["duplicate_temperature_consensus" if len(r) > 1 else "unique"] += 1
    maxima = []
    maximum_sum = None
    valid_windows = 0
    for i in range(1, 1081):
        t = start + i * minute
        window = [values.get(t - j * minute) for j in range(4, -1, -1)]
        if any(v is None for v in window):
            continue
        valid_windows += 1
        total = sum(window)
        if maximum_sum is None or total > maximum_sum:
            maximum_sum, maxima = total, []
        if total == maximum_sum:
            maxima.append({"endpoint_utc": t.isoformat(), "integer_f": window})
    core = [v for t, v in values.items() if start < t <= end]
    return {
        "schema": "APE.KDENHistoricalDescription.v1", "source": KDEN_SOURCE,
        "raw_sha256": expected_sha256, "raw_bytes": len(raw), "station": "03017/KDEN/DEN",
        "window_utc": {"start_exclusive": start.isoformat(), "end_inclusive": end.isoformat(), "trailing_minutes": 5},
        "unit": "°F", "expected_endpoints": 1080, "required_history_minutes": 4,
        "minute_status": {key: statuses[key] for key in ("missing", "conflicting_or_invalid", "duplicate_temperature_consensus", "unique")},
        "valid_windows": valid_windows, "excluded_windows": 1080 - valid_windows,
        "description": {"question": KDEN_DESCRIPTION, "maximum_f": maximum_sum / 5 if maximum_sum is not None else None,
                        "raw_point_maximum_f": max(core) if core else None, "ties": maxima,
                        "scope_vi": "Mô tả hồi cứu trên các cửa sổ đủ 5 phút; không suy ra cực đại của cửa sổ thiếu."},
        "probability": {"question": KDEN_PROBABILITY, "p": None,
                        "reason_vi": "Thiếu ngưỡng xác định, dự báo phân phối tương ứng và nhãn Tmax chuẩn ASOS: số nguyên °F không chứng minh độ chính xác, quy tắc làm tròn và QC gốc."},
        "limitations_vi": "Giá trị tính từ số nguyên lưu trữ, không phải Tmax vận hành chuẩn; hash xác minh tính toàn vẹn theo pin độc lập, không xác thực nguồn.",
    }
