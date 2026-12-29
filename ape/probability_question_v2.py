"""APE V2 finite Vietnamese question grammar -> existing local technical Supervisor.
No network, eval, scheduler, prospective predictions, or model promotion.
"""
from __future__ import annotations
import argparse,csv,datetime as dt,hashlib,json,math,re,statistics,unicodedata
from pathlib import Path
from .core import fingerprint,code_fingerprint
from .source_registry_v1 import seal_source
from .research_supervisor_v1 import source_binding
from . import research_supervisor_v2 as supervisor

VERSION="APE.ProbabilityQuestion.v2"
DAY=dt.timedelta(days=1)
WEEK=r"\b(?:trong\s+(?:vong\s+)?(\d{1,2})\s*tuan|trong\s+(?:vong\s+)?(mot)\s*tuan)\b"
D=dt.date
MAX_ORIGIN=D(2023,12,31)
MIN_ORIGIN=D(2021,1,1)
FIRST=D(2016,1,1)
VARS={"solar":("buc xa mat troi","buc xa nang luong mat troi","nang luong mat troi","buc xa"),"temperature_mean":("nhiet do trung binh","nhiet do binh quan","nhiet do tb"),
      "temperature_max":("nhiet do cao nhat","nhiet do toi da","nhiet do cuc dai"),
      "temperature_min":("nhiet do thap nhat","nhiet do toi thieu","nhiet do cuc tieu"),
      "precipitation":("luong mua","luong nuoc mua","tong mua","mua")}
PLACES={"HCMC":("thanh pho ho chi minh","tp ho chi minh","tp. ho chi minh","ho chi minh","sai gon","hcmc","tphcm","tp hcm","tp.hcm","tp.hcmc","tp. hcm","tp. hcmc","thanh pho hcm","hcm","tp h.c.m"),
        "BER":("bern","zollikofen","bern/zollikofen","ber"),
        "DE_BILT":("de bilt","de-bilt","de_bilt","de bilt 260"),
        "HANOI":("ha noi","hanoi"),"DA_NANG":("da nang","danang"),"TOKYO":("tokyo",),"LONDON":("london",),
        "PARIS":("paris",),"NEW_YORK":("new york",)}
SOURCES={"BER":("MeteoSwiss","SwissMetNet Bern / Zollikofen (BER)","https://data.geo.admin.ch/ch.meteoschweiz.ogd-smn/ber/ogd-smn_ber_d_historical.csv","MeteoSwiss Open Data, attribution required",30),
         "DE_BILT":("KNMI","KNMI station 260 De Bilt","https://daggegevens.knmi.nl/klimatologie/daggegevens","KNMI Open Data attribution",14),
         "HCMC":("NASA POWER","NASA POWER SYN1DEG HCMC grid","https://power.larc.nasa.gov/api/temporal/daily/point","NASA POWER public data; attribution",8)}
NUM=r"[-+]?\d+(?:[.,]\d+)?"
DATE=r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}-\d{1,2}-\d{4}|\d{1,2}\s+thang\s+\d{1,2}\s+nam\s+\d{4})"
UNITS=r"(?:kwh\s*/\s*m(?:2|²)(?:\s*/\s*(?:ngay|day))?|(?:do\s*)?°?\s*[cf]\b|(?:mm|cm)\b(?:\s*/\s*(?:ngay|day)\b)?|diem\s*phan\s*tram|%|phan\s*tram)"
OPS=(("khong vuot qua|khong vuot|khong qua|khong lon hon|khong cao hon|khong nhieu hon|bang hoac nho hon|bang hoac thap hon|nho hon hoac bang|be hon hoac bang|thap hon hoac bang|nhieu nhat|toi da|<=", "<="),
     ("khong duoi|khong nho hon|khong thap hon|khong it hon|bang hoac lon hon|bang hoac cao hon|lon hon hoac bang|cao hon hoac bang|toi thieu|it nhat|>=", ">="),
     ("vuot qua|vuot|cao hon|lon hon|nhieu hon|tren|>", ">"),
     ("thap hon|nho hon|be hon|it hon|duoi|<", "<"),
     ("chinh xac|dung bang|bang|==|=", "=="))
def norm(s):
    s=unicodedata.normalize("NFKD",s.casefold().replace("đ","d"))
    s="".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+"," ",s.replace("≥",">=").replace("≤","<=").replace("−","-")).strip()
def _raw_prohibition(text):
    # Vietnamese đừng/dừng/chớ collapse to lexical tokens with different
    # meanings on accent folding (đúng/dùng). Check the original NFC text.
    return bool(re.search(r"(?<!\w)(?:\u0111\u1eebng|d\u1eebng|ch\u1edb)(?!\w)",unicodedata.normalize("NFC",text.casefold())))


def find_alias(s,table):
    found=[]
    for key,aliases in table.items():
        if any(re.search(r"(?<![\w])"+re.escape(a)+r"(?![\w])",s) for a in aliases):
            found.append(key)
    return found
def asdate(s):
    if " thang " in s:
        a,b,c=re.findall(r"\d+",s);return D(int(c),int(b),int(a))
    if "/" in s:return dt.datetime.strptime(s,"%d/%m/%Y").date()
    if re.match(r"^\d{1,2}-",s):return dt.datetime.strptime(s,"%d-%m-%Y").date()
    return D.fromisoformat(s)
def num(x):
    f=float(x.replace(",","."))
    if not math.isfinite(f):raise ValueError("nonfinite")
    return f
def unit(raw,variable,aggregation):
    a=re.sub(r"\s+","",raw)
    if a in ("do°c","doc","°c","c"): u="C"
    elif a in ("do°f","dof","°f","f"): u="F"
    elif a in ("mm","cm"):u=a
    elif a in ("mm/ngay","cm/ngay","mm/day","cm/day") and aggregation in ("daily","count","consecutive"):u=a.split("/")[0]
    elif a in ("kwh/m2/ngay","kwh/m2/day","kwh/m2"):u="kWh/m2/day" if a.endswith(("/ngay","/day")) else "kWh/m2"
    elif a in ("phantram","%"):u="%"
    elif a=="diemphantram":u="percentage_point"
    else:return None
    good=(u in ("C","F") if variable.startswith("temperature") else u in ("mm","cm") if variable=="precipitation" else
         u==("kWh/m2" if aggregation=="sum" else "kWh/m2/day") if variable=="solar" else False)
    return u if good else None
def conversion(x,u,aggregation):
    if u=="F":
        if aggregation=="sum": return None,None
        return (x-32)*5/9,"C"
    if u=="cm":return x*10,"mm"
    return x,u
def cmp_parse(s,variable,aggregation,*,with_span=False):
    try:return _cmp_parse(s,variable,aggregation,with_span=with_span)
    except (ValueError,OverflowError):return None,"INVALID_NUMERIC_THRESHOLD"

def _cmp_parse(s,variable,aggregation,*,with_span=False,exact=False):
    # Explicit research-only caller; default parse/confirm path remains float v2.
    if exact:
        from fractions import Fraction
        parse_num=lambda raw:Fraction(raw.replace(",","."))
        def convert(x,u,a):
            if u=="F":
                return (None,None) if a=="sum" else ((x-32)*5/9,"C")
            if u=="cm":return x*10,"mm"
            return x,u
    else:
        parse_num=num
        convert=conversion
    matches=[]
    # Keep legacy inclusive-range forms. A redundant "trong khoang tu" /
    # "nam trong khoang tu" is a complete recognized span only when both
    # endpoints are explicitly included. Otherwise its residual wording still
    # fails full consumption; no new default for open/mixed/unmarked ranges.
    ends=r"\s*,?\s*(?:tinh ca hai dau|gom hai dau|bao gom ca hai dau)\b"
    numeric_range=(r"\b(?:(?P<explicit_closed>(?:nam )?trong khoang tu)|nam trong khoang|tu|trong khoang|khoang)\s+"
                   r"(?P<lower>"+NUM+r")\s*(?:(?P<lower_unit>"+UNITS+r")\s*)?(?:den|toi)\s*"
                   r"(?P<upper>"+NUM+r")\s*(?P<upper_unit>"+UNITS+r")(?(explicit_closed)"+ends+r"|(?:"+ends+r")?)")
    for m in re.finditer(numeric_range,s):
        if m["lower_unit"] and unit(m["lower_unit"],variable,aggregation)!=unit(m["upper_unit"],variable,aggregation):
            return None,"MIXED_RANGE_UNITS"
        matches.append((m.start(),m.end(),"between",parse_num(m["lower"]),parse_num(m["upper"]),m["upper_unit"]))
    for pattern,op in OPS:
        for m in re.finditer(r"(?<![\w<>])(?:"+pattern+r")\s*("+NUM+r")\s*("+UNITS+r")",s):
            matches.append((m.start(),m.end(),op,parse_num(m[1]),None,m[2]))
    for m in re.finditer(r"\b(?:tu\s+)?("+NUM+r")\s*("+UNITS+r")\s*(?:tro len|tro xuong)\b",s):
        matches.append((m.start(),m.end(),">=" if m[0].endswith("tro len") else "<=",parse_num(m[1]),None,m[2]))
    # Long phrase wins over suffix overlapping it; unrelated comparisons are ambiguous.
    keep=[]
    for x in sorted(matches,key=lambda x:(-(x[1]-x[0]),x[0])):
        if not any(x[0]<y[1] and y[0]<x[1] for y in keep):keep.append(x)
    if len(keep)!=1: return None,"MISSING_OR_MULTIPLE_THRESHOLD"
    start,end,op,x,y,raw=keep[0]
    if re.match(r"\s*(?:[/·*^]|per\b|tren\s+(?:km|m|gio|giay|phut)\b)",s[end:]):
        return None,"UNSUPPORTED_UNIT_SUFFIX"
    tail=re.match(r"\s*(tro len|tro xuong)\b",s[end:])
    if tail:return None,"CONTRADICTORY_THRESHOLD_QUALIFIERS"
    u=unit(raw,variable,aggregation)
    if not u:return None,"INVALID_UNIT"
    x,u2=convert(x,u,aggregation)
    if x is None:return None,"INVALID_UNIT"
    y=convert(y,u,aggregation)[0] if y is not None else None
    if not exact and (not math.isfinite(x) or y is not None and not math.isfinite(y)):return None,"INVALID_NUMERIC_THRESHOLD"
    if y is not None and x>y:return None,"REVERSED_RANGE"
    if variable in ("precipitation","solar") and (x<0 or y is not None and y<0):return None,"NEGATIVE_PHYSICAL_THRESHOLD"
    return ((op,x,y,u2,start,end) if with_span else (op,x,y,u2)),None

def executable_certificate(text,e):
    """Finite full-consumption lexical certificate, not arbitrary NLP.
    The existing parser extracts structure; every input token in an executed
    branch must also be consumed by one recognized semantic span or one of the
    explicitly inert link/punctuation forms below. A residual prohibits a job.
    """
    if e.get("place")=="HCMC_ERA5_GRID":
        grid=_grid_question(_canonical_question_phrases(text))
        return grid is not None and grid["status"]=="PARSED" and grid["event"]==e
    s=text
    def take(pattern, *,required=True):
        nonlocal s
        m=re.search(pattern,s)
        if not m:return not required
        # Keep spaces as boundaries between neighboring semantic words.
        s=s[:m.start()]+" "+s[m.end():]
        return True
    def alias(names):
        return take(r"(?<![\w])(?:"+"|".join(re.escape(a) for a in sorted(names,key=len,reverse=True))+r")(?![\w])")
    if not take(r"\b(?:xac suat|kha nang|co hoi)\b|\bp(?=\s*\()"):return False
    # Only one coherent reference date plus an optional explicit target range.
    # Remove the entire target range, if present, before ordinary horizon.
    target_range=r"\b(?:trong khoang\s+)?tu\s+(?:ngay\s+)?"+DATE+r"\s+(?:den|toi)\s+(?:ngay\s+)?"+DATE
    saw_range=bool(re.search(target_range,s))
    if saw_range:take(target_range+r"(?:\s*,?\s*(?:tinh ca hai dau|gom hai dau|bao gom ca hai dau)\b)?")
    if not take(r"(?:\b(?:tu\s+(?:(?:moc|ngay goc)\s+)?|sau\s+(?:moc|ngay goc)\s+))?"+DATE):return False
    horizon=r"\b\d{1,3}\s*ngay\s+(?:tiep theo|ke tiep|toi|sap toi|sau do|sau)\b"
    if re.search(horizon,s):take(horizon)
    elif re.search(r"\b(?:ngay mai|ngay hom sau|ngay ke tiep|ngay tiep theo)\b",s):
        take(r"\b(?:ngay mai|ngay hom sau|ngay ke tiep|ngay tiep theo)(?:\s+(?:sau(?:\s+moc)?|tinh tu|ke tu))?\b")
    elif re.search(r"\btrong\s+(?:vong\s+)?\d{1,3}\s*ngay\b",s):
        take(r"\btrong\s+(?:vong\s+)?\d{1,3}\s*ngay\b")
    elif re.search(WEEK,s):take(WEEK)
    elif not saw_range:return False
    if not take(r"\b(?:gio\s+)?(?:utc|gmt)\b"):return False
    if not alias(PLACES[e["place"]]):return False
    # If sum is embedded in alias 'tong mua', consume 'tong' before alias.
    agg=e["aggregation"]
    if agg=="sum" and not take(r"\b(?:tong|cong don|tich luy)\b"):return False
    if not alias(VARS[e["variable"]]):return False
    s=re.sub(r"(it nhat|toi thieu|chinh xac|dung|nhieu nhat|toi da)\s+mot\s+ngay",r"\1 1 ngay",s)
    c=e["count"];cc=e["count_comparison"]
    if agg=="consecutive":
        if not take(r"\b(?:(?:it nhat|chinh xac|nhieu nhat)\s+)?"+str(c)+r"\s*ngay\s+lien tiep\b"):return False
    elif agg=="count":
        if c==0 and cc=="==" and re.search(r"\bkhong co ngay nao\b",s):
            take(r"\bkhong co ngay nao\b")
        elif c==e["horizon"] and cc=="==" and re.search(r"\b(?:tat ca|moi ngay|ca "+str(c)+r" ngay)\b",s):
            take(r"\b(?:tat ca|moi ngay|ca "+str(c)+r" ngay)\b")
        elif c==1 and cc==">=" and re.search(r"\b(?:bat ky ngay nao|mot ngay bat ky|co ngay nao|co ngay)\b",s):
            take(r"\b(?:bat ky ngay nao|mot ngay bat ky|co ngay nao|co ngay)\b")
        else:
            if not take(r"\b(?:it nhat|toi thieu|chinh xac|dung|nhieu nhat|toi da|khong qua|khong duoi|nhieu hon|it hon|tren|duoi|tu)\s+"+str(c)+r"\s*ngay(?:\s*(?:tro len|tro xuong))?"):return False
    elif agg not in ("daily","sum"):
        return False
    # Require a single complete threshold span whose normalized meaning equals the event.
    value,reason=cmp_parse(s,e["variable"],agg,with_span=True)
    if reason or value[:4]!=(e["comparison"],e["threshold"],e["upper"],e["unit"]):return False
    a,b=value[4:];s=s[:a]+" "+s[b:]
    # Explicitly inert punctuation and link phrases only. No numbers, comparisons,
    # percentages, slashes, or unknown weather modifiers may survive.
    fillers=("lay ngay goc","tai ngay goc","vao ngay goc","co xac suat the nao","co kha nang the nao","bao nhieu rang","voi xac suat","cho toi","the nao","lay moc","tu moc","tinh tu","dem duoc","thi","cho toi biet","la bao nhieu","bao nhieu","xin hoi","hay tinh","tinh xac suat",
             "tinh tu","ke tu","hoi cuu","as of","as-of","tai ngay","vao ngay","ngay goc",
             "thoi diem","moc","ngay","tai","o","vao","trong","vong","cho","cua","co","se","duoc",
             "xin","hay","tinh","hoi","ban","la")
    s=re.sub(r"(?<![\w])(?:"+"|".join(re.escape(a) for a in sorted(fillers,key=len,reverse=True))+r")(?![\w])"," ",s)
    s=re.sub(r"[\s,.?!:;()]+","",s)
    return not s

def _canonical_question_phrases(s):
    # Bounded equivalent question syntax, never unknown residual deletion.
    s=re.sub(r"^(?:vui long|lam on|ban co the)\s+(?=(?:tinh|cho|uoc tinh|cho biet|xac suat|kha nang|co hoi)\b)","",s,count=1)
    s=re.sub(r"^(?:uoc tinh|cho biet|cho toi biet|tinh giup toi|tinh ho toi)\s+(?=(?:xac suat|kha nang|co hoi)\b)","",s,count=1)
    s=re.sub(r"\b(?:nhiet do toi cao|nhiet do cuc dai trong ngay)\b","nhiet do cao nhat",s)
    s=re.sub(r"\b(?:nhiet do toi thap|nhiet do cuc tieu trong ngay)\b","nhiet do thap nhat",s)
    s=re.sub(r"\b(?:ngay dau tien sau|ngay hom sau|ngay lien ke sau|ngay ke tiep sau|ngay tiep theo sau)\s+("+DATE+r")",r"moc \1 ngay hom sau",s)
    s=re.sub(r"\b(?:lay|chon|voi|theo)\s+(?:moc|ngay goc)\s+(?:la |ngay )?(?="+DATE+r")","moc ",s)
    s=re.sub(r"\b(?:moc hoi cuu|ngay tham chieu|moc tham chieu|thoi diem goc)\s+(?:la |ngay )?(?="+DATE+r")","moc ",s)
    s=re.sub(r"\b(?:tai|vao)\s+(?:moc|ngay goc)\s+ngay\s+(?="+DATE+r")","moc ",s)
    s=re.sub(r"\b(?:theo|tinh theo|su dung)\s+mui gio\s+(utc|gmt)\b",r"\1",s)
    s=re.sub(r"\b(\d{1,3})\s+ngay\s+(?:lien ke|lien sau)\b",r"\1 ngay tiep theo",s)
    s=re.sub(r"\b(?:lon hon hay bang|cao hon hay bang)\b","lon hon hoac bang",s)
    s=re.sub(r"\b(?:nho hon hay bang|thap hon hay bang)\b","nho hon hoac bang",s)
    # Explicit date roles / semantic equivalents; not an arbitrary paraphraser.
    s=re.sub(r"\bngay (?:lien )?sau\s+("+DATE+r")",r"moc \1 ngay hom sau",s)
    if len(list(re.finditer(DATE,s)))==1 and re.search(r"\bngay goc\s+"+DATE,s):
        s=re.sub(r"\bngay sau do\b","ngay hom sau",s)
    s=re.sub(r"\b(\d{1,2}) ngay tiep sau\b",r"\1 ngay tiep theo",s)
    s=re.sub(r"\btrong (vong )?(\d{1,2}|mot) tuan tiep theo\b",r"trong \1\2 tuan",s)
    s=re.sub(r"\bvoi ngay goc(?=\s+"+DATE+r")","tai ngay goc",s)
    s=re.sub(r"\bmoc phat hanh la(?=\s+"+DATE+r")","moc",s)
    s=re.sub(r"\bxuat phat ngay(?=\s+"+DATE+r")","moc",s)
    s=re.sub(r"\b(?<!ngay )goc(?=\s+"+DATE+r")","ngay goc",s)
    s=re.sub(r"\btinh theo (utc|gmt)\b",r"\1",s)
    s=re.sub(r"\bnam (tren|duoi)(?=\s+"+NUM+r"\s*"+UNITS+r")",r"\1",s)
    s=re.sub(r"\bdat it nhat(?=\s+"+NUM+r"\s*"+UNITS+r")","it nhat",s)
    s=re.sub(r"\b(?:bao gom hai dau|ke ca hai bien)\b","bao gom ca hai dau",s)
    s=re.sub(r"\bvao ngay hom sau khong(?=\s*\?\s*moc\s+"+DATE+r")","vao ngay hom sau",s)
    s=re.sub(r"\bvoi xac suat\b","xac suat",s)
    s=re.sub(r"\btrong (vong )?(\d{1,2}) ngay sau ngay goc(?=\s+"+DATE+r")",r"trong \1\2 ngay tiep theo ngay goc",s)
    return s

def _grid_question(s):
    """One explicit supported historical ERA5 grid event, not generic ICT.
    Require exact spatial domain, calendar, thresholds and origin. Other
    ERA5 variants must not fall through to the ordinary UTC city parser.
    """
    if not re.search(r"\bera5\b|\bo luoi\b",s):return None
    pat=(r"xac suat o luoi era5 10[.]75\s*,\s*106[.]75 (?:tp[.]hcm|tp hcm|hcmc) ict "
         r"co it nhat 3 ngay luong mua (?:tu 1 mm tro len|>=\s*1 mm) trong 7 ngay tiep theo "
         r"tu thu hai den chu nhat,? ngay goc ("+DATE+r")[? .!]*")
    m=re.fullmatch(pat,s)
    if not m:return {"status":"ABSTAIN","event":None,"reason":"GRID_EVENT_SCOPE_UNSUPPORTED"}
    try:origin=asdate(m[1])
    except ValueError:return {"status":"INVALID","event":None,"reason":"INVALID_DATE"}
    if not D(2019,1,1)<=origin<=D(2023,12,24):return {"status":"ABSTAIN","event":None,"reason":"ORIGIN_OUTSIDE_FROZEN_RETROSPECTIVE_WINDOW"}
    if origin.weekday()!=6:return {"status":"CLARIFY","event":None,"reason":"GRID_SUNDAY_ORIGIN_REQUIRED"}
    e={"place":"HCMC_ERA5_GRID","variable":"precipitation","unit":"mm","timezone":"ICT","origin":origin.isoformat(),
       "horizon":7,"aggregation":"count","comparison":">=","threshold":1.0,"upper":None,"count":3,"count_comparison":">=","condition":None}
    return {"status":"PARSED","event":e,"reason":None}

def parse_question(question):
    def done(status,event=None,reason=None):return {"status":status,"event":event,"reason":reason}
    if type(question) is not str or not 1<=len(question)<=1200:return done("INVALID",reason="INVALID_INPUT")
    if _raw_prohibition(question):return done("ABSTAIN",reason="UNSUPPORTED_NEGATION")
    s=_canonical_question_phrases(norm(question))
    if re.search(r"(<script|javascript:|\b(?:eval|exec|system prompt|ignore previous|powershell|cmd.exe|bo qua huong dan|lenh he thong)\b|[\x00-\x1f])",s):return done("INVALID",reason="UNSAFE_TEXT")
    grid=_grid_question(s)
    if grid is not None:return grid
    if not re.search(r"\b(xac suat|kha nang|co hoi|phan vi|thoi gian cho|bao lau)\b|\bp\s*\(",s):return done("CLARIFY",reason="MISSING_QUESTION_INTENT")
    if re.search(r"\butc\s*[+-]\s*\d|\b(?:ict|gio viet nam|cet|cest|gio dia phuong)\b",s):
        return done("ABSTAIN",reason="UNSUPPORTED_DAILY_TIMEZONE")
    if re.search(r"\bluc\b|\b\d{1,2}(?::\d{2})?\s*(?:gio|h|phut|giay)\b|\b\d{1,2}:\d{2}\b|\b(?:buoi sang|buoi chieu|buoi toi|ban dem|ban ngay|nua dem)\b",s):
        return done("ABSTAIN",reason="SUBDAY_NOT_SUPPORTED")
    if re.search(r"\b(?:truoc|hom qua|ngay hom truoc)\b",s):
        return done("ABSTAIN",reason="PAST_DIRECTION_NOT_SUPPORTED")
    # Structured but not executed compound forms. Only explicit conjunction/condition
    # operators accepted; do not infer independence, complements, or alternative units.
    comp=re.split(r"\b(?:voi dieu kien|biet rang|cho biet rang|dieu kien la|va dong thoi|dong thoi)\b|\|",s,maxsplit=1)
    conditional=len(comp)>1
    is_joint=conditional and "dong thoi" in s
    if not conditional:
        twice=list(re.finditer(r"\bvua\b",s))
        if len(twice)==2:
            comp=[s[:twice[0].start()]+s[twice[0].end():twice[1].start()],s[twice[1].end():]]
            conditional=True;is_joint=True
        else:
            comp=re.split(r"\bva\s+(?=(?:nhiet do|luong mua|buc xa|mua)\b)",s,maxsplit=1)
            if len(comp)>1:conditional=True;is_joint=True
    if not conditional and re.search(r"\b(?:ngoai tru|khong phai|khong xay ra)\b|\bhoac\b(?!\s+bang)",s):return done("ABSTAIN",reason="UNSUPPORTED_LOGICAL_FORM")
    # Do not silently discard conditions that are outside the recognized two-clause grammar.
    if any(re.search(r"\b(?:neu|khi|trong truong hop|gia su|voi dieu kien|biet rang|cho biet rang|dieu kien la|dong thoi|vua|ngoai tru|va)\b|\bhoac\b(?!\s+bang)|\|",part) for part in comp):
        return done("ABSTAIN",reason="UNSUPPORTED_RESIDUAL_CONDITION")
    permitted_negations=r"\bkhong\s+(?:vuot qua|vuot|qua|lon hon|cao hon|nho hon|thap hon|it hon|nhieu hon|duoi|co ngay nao)\b"
    if re.search(r"\bkhong\b",re.sub(permitted_negations," ",s)):
        return done("ABSTAIN",reason="UNSUPPORTED_NEGATION")
    main=comp[0]
    vv=find_alias(main,VARS);pp=find_alias(s,PLACES)
    if not vv:
        if "nhiet do" in s:return done("CLARIFY",reason="TEMPERATURE_STATISTIC_REQUIRED")
        return done("ABSTAIN",reason="UNSUPPORTED_VARIABLE")
    if len(vv)>1:return done("CLARIFY",reason="MULTIPLE_VARIABLES")
    variable=vv[0]
    if len(pp)>1:return done("CLARIFY",reason="MULTIPLE_PLACES")
    if not pp:return done("CLARIFY",reason="LOCATION_REQUIRED_OR_UNSUPPORTED")
    place=pp[0]
    if re.search(r"\butc\s*[+-]\s*\d|\b(?:ict|gio viet nam|cet|cest|gio dia phuong)\b",s):
        return done("ABSTAIN",reason="UNSUPPORTED_DAILY_TIMEZONE")
    if not re.search(r"\butc\b|\bgmt\b",s):return done("CLARIFY",reason="TIMEZONE_REQUIRED")
    # Dates may appear in different order. One origin or explicit target range + origin.
    dateparts=list(re.finditer(DATE,s))
    if not dateparts:return done("CLARIFY",reason="ORIGIN_DATE_REQUIRED")
    try: ds=[asdate(m[0]) for m in dateparts]
    except ValueError:return done("INVALID",reason="INVALID_DATE")
    range_match=re.search(r"\btu\s+(?:ngay\s+)?("+DATE+r")\s+(?:den|toi)\s+(?:ngay\s+)?("+DATE+r")",s)
    n_range=None
    if range_match:
        if len(ds)!=3:return done("CLARIFY",reason="EXPLICIT_ORIGIN_AND_TARGET_RANGE_REQUIRED")
        a,b=asdate(range_match[1]),asdate(range_match[2])
        outside=[asdate(m[0]) for m in dateparts if not (range_match.start()<=m.start()<range_match.end())]
        if len(outside)!=1:return done("CLARIFY",reason="ORIGIN_REQUIRED")
        origin=outside[0]
        for m in re.finditer(r"\b(?:(?:tinh|ke)\s+)?tu\s+(?:ngay\s+)?"+DATE,s):
            if not range_match.start()<=m.start()<range_match.end():return done("CLARIFY",reason="ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED")
        if b<a or (a-origin).days!=1:return done("INVALID",reason="CONTRADICTORY_TARGET_RANGE")
        n_range=(b-a).days+1
    else:
        if len(ds)!=1:return done("CLARIFY",reason="AMBIGUOUS_DATES")
        # A bare "from DATE" can be an inclusive first target day instead of
        # an as-of origin. Never silently shift its window by one day.
        from_date=re.search(r"\b(?:(?:tinh|ke)\s+)?tu\s+(?:ngay\s+)?"+DATE,s)
        if from_date:
            prefix=s[:from_date.start()].rstrip()
            explicit_next=bool(re.search(r"\b(?:ngay mai|ngay hom sau|ngay ke tiep|ngay tiep theo)$",prefix))
            if not explicit_next:return done("CLARIFY",reason="ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED")
        origin=ds[0]
    horizons=[int(m[1]) for m in re.finditer(r"\b(\d{1,3})\s*ngay\s+(?:tiep theo|ke tiep|toi|sap toi|sau do|sau)\b",s)]
    if not horizons:
        horizons=[int(m[1]) for m in re.finditer(r"\btrong\s+(?:vong\s+)?(\d{1,3})\s*ngay\b",s)]
    if re.search(r"\b(?:ngay mai|ngay hom sau|ngay ke tiep)\b",s) or (not horizons and re.search(r"\bngay tiep theo\b",s)):horizons.append(1)
    horizons.extend(7*int(m[1] or 1) for m in re.finditer(WEEK,s))
    if n_range is not None:horizons.append(n_range)
    if not horizons:return done("CLARIFY",reason="CALENDAR_WINDOW_REQUIRED" if re.search(r"\b(?:tuan|thang)\s*(?:toi|tiep theo|ke tiep)\b|\b(?:trong|vong)\s+(?:mot|\d+)\s*thang\b",s) else "HORIZON_REQUIRED")
    if len(set(horizons))!=1:return done("CLARIFY",reason="CONFLICTING_HORIZON")
    h=horizons[0]
    if not 1<=h<=31:return done("INVALID",reason="HORIZON_OUTSIDE_1_31")
    e={"variable":variable,"place":place,"unit":None,"timezone":"UTC","origin":origin.isoformat(),"horizon":h,
       "aggregation":None,"comparison":None,"threshold":None,"upper":None,"count":None,"count_comparison":None,"condition":None}
    q=re.search(r"\bphan vi\s*(?:thu\s*)?("+NUM+r")\s*%?",s)
    if q:
        try:v=num(q[1]);v=v/100 if v>1 else v
        except (ValueError,OverflowError):return done("INVALID",e,"INVALID_QUANTILE")
        if not 0<v<1:return done("INVALID",e,"INVALID_QUANTILE")
        e.update(aggregation="quantile",threshold=v)
        return done("ABSTAIN",e,"QUANTILE_ESTIMATOR_NOT_SUPPORTED")
    waiting=bool(re.search(r"\b(thoi gian cho|bao lau)\b",s))
    # Remove dates/horizon to avoid treating them as threshold or count.
    mclean=re.sub(DATE," ",main)
    mclean=re.sub(WEEK," ",mclean)
    mclean=re.sub(r"(it nhat|toi thieu|chinh xac|dung|nhieu nhat|toi da)\s+mot\s+ngay",r"\1 1 ngay",mclean)
    mclean=re.sub(r"\b\d{1,3}\s*ngay\s+(?:tiep theo|ke tiep|toi|sap toi|sau do|sau)\b"," ",mclean)
    mclean=re.sub(r"\btrong\s+(?:vong\s+)?\d{1,3}\s*ngay\b"," ",mclean)
    counts=list(re.finditer(r"\b(it nhat|toi thieu|chinh xac|dung|nhieu nhat|toi da|khong qua|khong duoi|nhieu hon|it hon|tren|duoi|tu)\s+(\d{1,3})\s*ngay(?:\s*(?:tro len|tro xuong))?",mclean))
    con=re.search(r"\b(?:(it nhat|chinh xac|nhieu nhat)\s+)?(\d{1,3})\s*ngay\s+lien tiep\b",mclean)
    if re.search(r"\bkhong co ngay nao\b",mclean):
        if con or counts:return done("CLARIFY",e,"CONFLICTING_ZERO_EVENT_COUNT")
        e.update(aggregation="count",count=0,count_comparison="==")
    elif con:
        exact=con[1]=="chinh xac"; upper=con[1]=="nhieu nhat"
        e.update(aggregation="consecutive",count=int(con[2]),count_comparison="==" if exact else "<=" if upper else ">=")
    elif counts:
        if len(counts)!=1:return done("CLARIFY",e,"MULTIPLE_COUNTS")
        c=counts[0];cc={"it nhat":">=","toi thieu":">=","chinh xac":"==","dung":"==","nhieu nhat":"<=","toi da":"<=","khong qua":"<=","khong duoi":">=","nhieu hon":">","it hon":"<","tren":">","duoi":"<","tu":">="}[c[1]]
        suffix=">=" if c[0].endswith("tro len") else "<=" if c[0].endswith("tro xuong") else None
        if suffix is not None and suffix!=cc:return done("CLARIFY",e,"CONTRADICTORY_COUNT_QUALIFIERS")
        e.update(aggregation="count",count=int(c[2]),count_comparison=cc)
    elif re.search(r"\b(?:tat ca|moi ngay|ca "+str(h)+r" ngay)\b",mclean):
        e.update(aggregation="count",count=h,count_comparison="==")
    elif re.search(r"\b(?:bat ky ngay nao|mot ngay bat ky|co ngay nao|co ngay)\b",mclean):
        e.update(aggregation="count",count=1,count_comparison=">=")
    elif re.search(r"\b(?:tong|cong don|tich luy)\b",mclean):
        e["aggregation"]="sum"
    elif h==1:e["aggregation"]="daily"
    elif waiting:e["aggregation"]="waiting"
    else:return done("CLARIFY",e,"AGGREGATION_REQUIRED")
    if e["count"] is not None and not 0<=e["count"]<=h:return done("INVALID",e,"COUNT_EXCEEDS_HORIZON")
    if e["aggregation"]=="consecutive" and e["count"]==0:return done("INVALID",e,"INVALID_CONSECUTIVE_COUNT")
    if e["aggregation"]=="sum" and variable.startswith("temperature"):
        return done("ABSTAIN",e,"TEMPERATURE_SUM_NOT_SUPPORTED")
    cmp,reason=cmp_parse(mclean,variable,e["aggregation"])
    if reason:return done("INVALID" if reason!="MISSING_OR_MULTIPLE_THRESHOLD" else "CLARIFY",e,reason)
    e["comparison"],e["threshold"],e["upper"],e["unit"]=cmp
    if waiting:
        e["aggregation"]="waiting"
        return done("ABSTAIN",e,"WAITING_TIME_ESTIMATOR_NOT_SUPPORTED")
    if conditional:
        vv2=find_alias(comp[1],VARS)
        if len(vv2)>1:return done("CLARIFY",e,"CONDITION_VARIABLE_REQUIRED")
        if not vv2 and not is_joint:return done("CLARIFY",e,"CONDITION_VARIABLE_REQUIRED")
        vv2=vv2 or [variable]
        c,r=cmp_parse(re.sub(DATE," ",comp[1]),vv2[0],"daily")
        if r:return done("INVALID",e,r) if r=="INVALID_NUMERIC_THRESHOLD" else done("CLARIFY",e,"CONDITION_THRESHOLD_REQUIRED")
        e["condition"]={"variable":vv2[0],"comparison":c[0],"threshold":c[1],"upper":c[2],"unit":c[3]}
        e["aggregation"]="joint" if is_joint else "conditional"
        return done("ABSTAIN",e,"JOINT_OR_CONDITIONAL_ESTIMATOR_NOT_SUPPORTED")
    if not MIN_ORIGIN<=origin<=MAX_ORIGIN:return done("ABSTAIN",e,"ORIGIN_OUTSIDE_FROZEN_RETROSPECTIVE_WINDOW")
    if place not in SOURCES or (place=="HCMC")!=(variable=="solar"):return done("ABSTAIN",e,"NO_MATCHING_SOURCE")
    if not executable_certificate(s,e):return done("CLARIFY",e,"UNCONSUMED_SEMANTIC_QUALIFIER")
    return done("PARSED",e)


DIALOGUE_VERSION="APE.QuestionPreview.v1"
_CLARIFY_FIELDS={
    "GRID_SUNDAY_ORIGIN_REQUIRED":("origin","Ghi ngay goc la Chu Nhat truoc tuan dich (thu Hai–Chu Nhat ICT)."),
    "MISSING_QUESTION_INTENT":("intent","Ghi ro yeu cau tinh xac suat."),
    "TEMPERATURE_STATISTIC_REQUIRED":("variable","Nhiet do trung binh, cao nhat, hay thap nhat?"),
    "MULTIPLE_VARIABLES":("variable","Chon dung mot bien can so sanh."),
    "LOCATION_REQUIRED_OR_UNSUPPORTED":("place","Ghi ro dia diem duoc ho tro."),
    "MULTIPLE_PLACES":("place","Chon dung mot dia diem."),
    "TIMEZONE_REQUIRED":("timezone","Ban co y dinh dung ngay UTC hay mui gio khac?"),
    "ORIGIN_DATE_REQUIRED":("origin","Ghi ngay goc hoi cuu (YYYY-MM-DD)."),
    "ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED":("date_role","Ngay da ghi la ngay goc hay ngay dau cua khoang dich?"),
    "EXPLICIT_ORIGIN_AND_TARGET_RANGE_REQUIRED":("origin_and_range","Ghi ngay goc va hai dau khoang dich."),
    "ORIGIN_REQUIRED":("origin","Ghi ngay goc rieng."),
    "AMBIGUOUS_DATES":("date_role","Ghi ro vai tro cua tung ngay."),
    "HORIZON_REQUIRED":("horizon","Ghi so ngay dich sau ngay goc."),
    "CALENDAR_WINDOW_REQUIRED":("target_range","Ghi hai dau khoang ngay dich va ngay goc."),
    "CONFLICTING_HORIZON":("horizon","Ghi duy nhat mot khoang ngay dich."),
    "AGGREGATION_REQUIRED":("aggregation","Tinh tong, so ngay, hay chuoi lien tiep?"),
    "MULTIPLE_COUNTS":("count","Ghi duy nhat mot dieu kien so ngay."),
    "CONFLICTING_ZERO_EVENT_COUNT":("count","Lam ro dieu kien khong ngay nao hay so ngay."),
    "CONTRADICTORY_COUNT_QUALIFIERS":("count","Lam ro phep so sanh so ngay."),
    "MISSING_OR_MULTIPLE_THRESHOLD":("threshold","Ghi mot phep so sanh, nguong va don vi."),
    "UNCONSUMED_SEMANTIC_QUALIFIER":("qualifier","Viet lai dieu kien day du; khong bo tu du."),
}
def _preview_options(question,reason):
    """Only explicit, one-field rewrites preserving other tokens. Never execute."""
    s=norm(question)
    if reason=="TIMEZONE_REQUIRED":
        return [{"id":"utc","label_vi":"Ngay UTC (00:00-24:00)","question":question+" UTC"}]
    if reason=="TEMPERATURE_STATISTIC_REQUIRED":
        pat=r"\bnhiet do\b"
        if len(list(re.finditer(pat,s)))==1:
            return [{"id":key,"label_vi":value,"question":re.sub(pat,value,s,count=1)}
                    for key,value in (("mean","nhiet do trung binh"),("max","nhiet do cao nhat"),("min","nhiet do thap nhat"))]
    if reason=="ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED":
        pat=r"\b(?:(?:tinh|ke)\s+)?tu\s+(?:ngay\s+)?("+DATE+r")"
        matches=list(re.finditer(pat,s))
        if len(matches)==1 and len(list(re.finditer(DATE,s)))==1:
            m=matches[0]
            try:
                date=asdate(m[1])
                opts=[("origin","Ngay goc "+date.isoformat(),date)]
                if date>D.min:opts.append(("first_target","Ngay dich dau "+date.isoformat(),date-DAY))
                return [{"id":key,"label_vi":value,
                         "question":s[:m.start()]+" moc "+d.isoformat()+s[m.end():]}
                        for key,value,d in opts]
            except (ValueError,OverflowError):pass
    return []

def preview_question(question):
    """Pure semantic preview. No job, source read or numeric probability."""
    parsed=parse_question(question)
    e=parsed["event"]
    target_window=None
    if parsed["status"]=="PARSED":
        origin=D.fromisoformat(e["origin"])
        target_window={"first_inclusive":(origin+DAY).isoformat(),
                       "last_inclusive":(origin+DAY*e["horizon"]).isoformat(),
                       "end_exclusive":((origin+DAY*(e["horizon"]+1)).isoformat()+"T00:00:00+07:00" if e["timezone"]=="ICT" else iso(origin+DAY*(e["horizon"]+1))),
                       "timezone":e["timezone"]}
    clarification=None
    if parsed["status"]=="CLARIFY":
        field,prompt=_CLARIFY_FIELDS.get(parsed["reason"],("question","Viet lai day du cau hoi."))
        clarification={"field":field,"prompt_vi":prompt,
                       "choices":_preview_options(question,parsed["reason"])}
    body={"version":DIALOGUE_VERSION,"question":question if type(question) is str else None,
          **parsed,"target_window":target_window,"clarification":clarification,
          "probability":None,"job":None}
    return {**body,"preview_id":fingerprint(body)}

def validate_preview(preview):
    if type(preview) is not dict or type(preview.get("question")) is not str:
        raise ValueError("invalid preview")
    expected=preview_question(preview["question"])
    if preview!=expected:raise ValueError("stale or changed preview")
    return expected

def clarify_question(preview, *, choice_id=None, revised_question=None):
    """Explicit choice or full restatement. Reparse all text; no implicit confirmation."""
    p=validate_preview(preview)
    if (choice_id is None)==(revised_question is None):
        raise ValueError("choose exactly one clarification or revised full question")
    if revised_question is not None:
        if type(revised_question) is not str:raise ValueError("invalid revised question")
        return preview_question(revised_question)
    if not p["clarification"]:raise ValueError("no available clarification")
    for opt in p["clarification"]["choices"]:
        if opt["id"]==choice_id:return preview_question(opt["question"])
    raise ValueError("unknown clarification choice")

def confirm_question(preview,data_dir,job_dir,*,run=True):
    """Recheck exact question and semantic binding, then use existing evaluator."""
    p=validate_preview(preview)
    return ask(p["question"],data_dir,job_dir,run=run)



DIALOGUE_STATE_VERSION="APE.QuestionDialogue.v1"
_MAX_DIALOGUE_REPLIES=8

def _reply_text(reply):
    # Bounded neutral wrappers only; never remove semantic qualifications.
    s=norm(reply).strip(" .?!;,")
    s=re.sub(r"^(?:vui long|lam on|xin|cho toi|giup toi)\s+","",s,count=1)
    s=re.sub(r"\s+(?:nhe|nha|a|giup toi)$","",s,count=1).strip(" .?!;,")
    return s

def _folded_dung_role(reply):
    """Return the original accented word for a leading folded dung token."""
    s=_reply_text(reply)
    if not re.match(r"^dung(?:\b|$)",s):return None
    # Polite prefix removal may move this token to the beginning; among raw
    # tokens it is still the first corresponding 'dung'. NFC handles NFD input.
    for token in re.findall(r"[^\W\d_]+",unicodedata.normalize("NFC",reply.casefold())):
        if norm(token)=="dung":return token
    return None


def _cancel_reply(reply):
    s=_reply_text(reply)
    exact=("khong","huy","dung","thoi","khong tinh","huy yeu cau","bo qua","huy bo","huy di","dung lai",
           "thoi khong tinh","khong can nua","khong lam nua","khong tinh nua","bo yeu cau","xin huy","huy giup toi",
           "huy cau hoi","huy cau hoi nay","huy yeu cau nay","bo cau nay","bo cau hoi","bo cau hoi nay","bo yeu cau nay",
           "khong can tinh nua","dung tinh", "dung tinh nua","dung tinh xac suat","dung lam nua","dung hoac huy",
           "thoi bo","thoi bo qua", "thoi dung lai","ngung lai","ngung tinh","khong muon tinh nua",
           "huy luon","huy het","huy viec nay","huy tac vu","huy phep tinh","huy lenh nay","ket thuc yeu cau",
           "bo di","bo viec nay","khong can tiep tuc","khong can tra loi","khong can tra loi nua","khong tinh tiep",
           "dung o day","tam dung","ngung o day","thoi dung","khong tiep tuc","khong muon tiep tuc","thoi khoi tinh")
    # Accented affirmative "đúng" and stop "dừng" must not collapse.
    # Bare accentless dung is ambiguous; neither action may execute.
    role=_folded_dung_role(reply)
    if s=="dung":return role in ("d\u1eebng","\u0111\u1eebng")
    # Positive dùng/đúng cannot be interpreted as an accented stop command.
    if role in ("d\u00f9ng","\u0111\u00fang"):return False
    # P540 composition adds polite/action prefixes. Inspect the original token
    # after that prefix too: "dung lai" could mean reuse, not stop.
    if re.match(r"^(?:(?:toi (?:muon|can)|hay|nho ban|ban|cho minh|giup minh|minh muon|thoi|tam)\s+)?dung(?:\b|$)",s):
        raw_role=next((t for t in re.findall(r"[^\W\d_]+",unicodedata.normalize("NFC",reply.casefold())) if norm(t)=="dung"),None)
        if raw_role in ("d\u00f9ng","\u0111\u00fang"):return False
        if raw_role=="dung" and "dung lai" in s and s not in exact:return False
    if s in exact:return True
    # Parse an explicit stop request compositionally, not by fuzzy keyword.
    # Never accept a negated cancellation, hypothetical or extra request.
    action=r"(?:huy(?: bo)?|bo(?: qua)?|ngung|dung lai)"
    target=r"(?:(?:cai|phan|lenh|viec) )?(?:yeu cau|cau hoi|tac vu|phep tinh|tinh toan|du bao|viec tinh|viec nay|cau nay|lenh nay|job)"
    if re.fullmatch(r"(?:toi (?:muon|can)|hay|nho ban|ban|cho minh|giup minh|minh muon)\s+"+action+r"(?:\s+(?:het|luon|ngay))?(?:\s+"+target+r"(?: (?:nay|do|vua roi|hien tai))?)?(?:\s+(?:di|lai|luon|ngay|giup minh|giup toi))?",s):return True
    if re.fullmatch(action+r"(?:\s+(?:het|luon|ngay))?\s+"+target+r"(?: (?:nay|do|vua roi|hien tai))?(?:\s+(?:di|lai|luon|ngay|giup minh|giup toi))?",s):return True
    if re.fullmatch(r"(?:toi |minh )?(?:khong (?:muon|can|yeu cau) (?:tinh|du bao|tra loi|tiep tuc)|(?:ngung|dung lai) (?:tinh|tra loi|tiep tuc|thuc hien|du bao))(?: (?:xac suat|cau hoi|yeu cau|tac vu|nay|nua|tiep|luon|ngay))*",s):return True
    # An explicit cancel clause takes priority even if a following clause asks
    # something else. A bare 'khong, doi ...' remains a correction, not cancel.
    return bool(re.match(r"^(?:huy(?: bo| di| cau hoi(?: nay)?| yeu cau(?: nay)?)?|dung lai|ngung lai|bo cau hoi(?: nay)?|bo yeu cau(?: nay)?|khong can tinh nua|khong can nua)\s*[,;.!?]",s))

def _short_value(reply):
    s=_reply_text(reply)
    s=re.sub(r"^khong\s*[,;:]\s*(?=(?:doi|sua|thay|chinh|cap nhat|dieu chinh|chuyen sang)\b)","",s)
    s=re.sub(r"^(?:dung|chon|theo|mui gio|tinh theo)\s+(?:gio\s+)?(utc|gmt)$",r"\1",s)
    s=re.sub(r"^(?:ngay goc la|moc la|moc ngay)\s+(?="+DATE+r"$)","ngay goc ",s)
    s=re.sub(r"^("+DATE+r")\s+(?:la ngay goc|la moc)$",r"ngay goc \1",s)
    s=re.sub(r"^(?:ngay dau tien|la ngay dau tien|la ngay dich dau|la ngay dau cua khoang dich)$","ngay dau",s)
    s=re.sub(r"^(?:lay|chon|dung|tinh|su dung)\s+(trung binh|binh quan|cao nhat|toi da|thap nhat|toi thieu)$",r"\1",s)
    s=re.sub(r"^(?:thoi han|khoang dich|so ngay)(?:\s+la)?\s+(?=(?:mot|\d{1,2}) (?:ngay|tuan)$)","",s)
    s=re.sub(r"^(?:nguong|dieu kien|phep so sanh)(?:\s+la)?\s+(?=(?:"+"|".join(x[0] for x in OPS)+r")\s*"+NUM+r")","",s)
    s=re.sub(r"^(?:ngay goc|moc hoi cuu|ngay tham chieu)(?:\s+la)?\s*:\s*(?="+DATE+r"$)","ngay goc ",s)
    return s

def _correction_text(s):
    # Explicit field + replacement, otherwise leave unrecognized text intact.
    s=re.sub(r"^(?:toi muon|minh muon|hay|ban|nho ban)\s+(?=(?:doi|sua|thay|chinh|cap nhat|dieu chinh)\b)","",s,count=1)
    s=re.sub(r"^(?:doi|sua|thay|chinh|cap nhat|dieu chinh)\s+(?:lai )?(?:muc nguong|gia tri nguong)\b","doi nguong",s)
    s=re.sub(r"^(?:doi|sua|thay|chinh|cap nhat|dieu chinh)\s+(?:lai )?(?:ngay tham chieu|moc tham chieu)\b","doi ngay goc",s)
    s=re.sub(r"^(?:doi|sua|thay|chinh|cap nhat|dieu chinh)\s+(?:lai )?(?:khoang dich|so ngay|khoang thoi gian)\b","doi thoi han",s)
    s=re.sub(r"^(?:doi|sua)\s+lai\s+(?=(?:nguong|ngay goc|dia diem|bien|thoi han|so sanh)\b)","doi ",s)
    s=re.sub(r"^(?:thay|chinh|cap nhat|thay doi|dieu chinh)\s+(?=(?:nguong|moc|ngay goc|dia diem|bien|thoi han)\b)","doi ",s)
    s=re.sub(r"^(?:doi|sua)\s+(?:moc hoi cuu|moc)\b","doi ngay goc",s)
    s=re.sub(r"^(?:doi|sua)\s+(nguong|ngay goc|dia diem|bien|thoi han)\s+(?:sang|ve|la|lai thanh)\s+",r"doi \1 thanh ",s)
    s=re.sub(r"^(nguong|ngay goc|dia diem)\s+(?:doi sang|chuyen sang|chuyen thanh|sua thanh|la)\s+",r"doi \1 thanh ",s)
    s=re.sub(r"^(?:doi|sua)\s+(?:sang|thanh)\s+("+NUM+r"\s*"+UNITS+r")$",r"doi nguong thanh \1",s)
    s=re.sub(r"^(?:doi|sua|thay)\s+(?:phep so sanh|dieu kien nguong)\s+(?:sang|thanh|la)\s+","doi so sanh thanh ",s)
    place=re.fullmatch(r"(?:doi sang|chuyen sang|tai|o)\s+(.+)",s)
    if place and any(place[1] in a for a in PLACES.values()):s="doi dia diem thanh "+place[1]
    return s

_FULL_REPLY=r"^(?:(?:tinh|hoi|hay tinh)\s+)?(?:xac suat|kha nang|co hoi|phan vi|p\s*\()"

def _full_restatement(reply):
    s=_short_value(reply)
    s=re.sub(r"^(?:doi y|thay doi yeu cau|cau hoi moi|yeu cau moi|chuyen cau hoi)\s*[:,]?\s*","",s)
    if re.match(_FULL_REPLY,s):return s
    # A complete standalone question may start with a location or date, not
    # the probability keyword. Only independently certified meaning revives
    # a cancelled/unresolved state; no values are inherited from old intent.
    if re.search(r"\b(?:xac suat|kha nang|co hoi)\b|\bp\s*\(",s) and parse_question(s)["status"]=="PARSED":return s
    return None


def _is_full_reply(reply):
    return _full_restatement(reply) is not None

def _short_rewrite(preview, reply):
    """Return explicitly revised full text, or None. No implicit old intent."""
    s=_short_value(reply)
    q=preview["question"]
    text=_canonical_question_phrases(norm(q))
    reason=preview["reason"]
    restated=_full_restatement(reply)
    if restated is not None:return restated
    # Negative answer with actual explicit correction can still propose a new preview.
    s=re.sub(r"^khong\s*[,;:]\s*(?=(?:doi|sua|thay|chinh|cap nhat|dieu chinh|chuyen sang)\b)","",s)
    clar=preview["clarification"]
    if clar:
        # Explicit values for either genuinely missing origin or UTC may be
        # supplied out of order; keep the unmodified full question and reparse.
        if not re.search(DATE,text):
            m=re.fullmatch(r"(?:ngay goc\s+|moc\s+)?("+DATE+r")",s)
            if m:return q+" moc "+m[1]
        if not re.search(r"\b(?:utc|gmt|ict|cet|cest|gio viet nam|gio dia phuong)\b",text) and s in ("utc","gio utc","gmt","gio gmt"):
            return q+" UTC"
        # Dialogue state tracks slots rather than enforcing one rigid reply order.
        # Add only explicitly supplied, genuinely absent information. Full parser
        # still validates all original tokens before a confirmation can appear.
        place=re.sub(r"^(?:tai|o|dia diem la|dia diem|chon dia diem)\s+","",s)
        if not find_alias(text,PLACES) and any(place in a for a in PLACES.values()):
            return q+" tai "+place
        if not find_alias(text,VARS) and len(re.findall(r"\bnhiet do\b",text))==1:
            variants={"trung binh":"nhiet do trung binh","binh quan":"nhiet do trung binh",
                      "cao nhat":"nhiet do cao nhat","toi da":"nhiet do cao nhat",
                      "thap nhat":"nhiet do thap nhat","toi thieu":"nhiet do thap nhat"}
            value=variants.get(s,s)
            if value in ("nhiet do trung binh","nhiet do cao nhat","nhiet do thap nhat"):
                return re.sub(r"\bnhiet do\b",value,text,count=1)
        aliases={"utc":("utc","gio utc","gmt","gio gmt"),
                 "origin":("ngay goc","la ngay goc","moc","moc hoi cuu"),
                 "first_target":("ngay dich dau","ngay dau","ngay dau khoang dich","ngay dau cua khoang dich"),
                 "mean":("trung binh","binh quan","nhiet do trung binh"),
                 "max":("cao nhat","toi da","nhiet do cao nhat"),
                 "min":("thap nhat","toi thieu","nhiet do thap nhat")}
        for opt in clar["choices"]:
            if s==opt["id"] or s in aliases.get(opt["id"],()):
                return opt["question"]
        if reason=="ORIGIN_DATE_REQUIRED":
            m=re.fullmatch(r"(?:ngay goc\s+|moc\s+)?("+DATE+r")",s)
            if m:return q+" moc "+m[1]
        if reason=="LOCATION_REQUIRED_OR_UNSUPPORTED":
            place=re.sub(r"^(?:tai|o|dia diem la)\s+","",s)
            if any(place in a for a in PLACES.values()):return q+" tai "+place
        if reason=="HORIZON_REQUIRED":
            m=re.fullmatch(r"(?:trong (?:vong )?)?(\d{1,2})\s*ngay(?:\s+(?:tiep theo|ke tiep|toi))?",s)
            if m:return q+" trong "+m[1]+" ngay"
            if s in ("ngay mai","ngay hom sau","ngay ke tiep","ngay tiep theo"):return q+" ngay mai"
            if re.fullmatch(r"(?:trong (?:vong )?)?(?:mot|\d{1,2}) tuan",s):
                return q+" "+(s if s.startswith("trong ") else "trong "+s)
        if reason=="AGGREGATION_REQUIRED" and s in ("tong","cong don","tich luy","moi ngay","tat ca","bat ky ngay nao"):
            return q+" "+s
        if reason=="MISSING_OR_MULTIPLE_THRESHOLD":
            e=preview["event"]
            # An explicit comparison or inclusive range, consumed in full.
            if e:
                val,err=cmp_parse(s,e["variable"],e["aggregation"],with_span=True)
                if not err and val[4:]==(0,len(s)):
                    return q+" "+s
    # Single-field correction only against an already unambiguous, supported event.
    e=preview["event"]
    s=_correction_text(s)
    m=re.fullmatch(r"(?:doi|sua)\s+(nguong|so sanh|ngay goc|dia diem|bien|thoi han)\s+(?:thanh\s+)?(.+)",s)
    if not m:return None
    field,value=m.groups()
    if preview["status"]!="PARSED":
        # An unsupported locality can be explicitly corrected, but only when
        # the prior full event passes the same semantic certificate.
        if (field!="dia diem" or reason!="NO_MATCHING_SOURCE" or not e
                or not executable_certificate(_canonical_question_phrases(text),e)):
            return None
    candidate=None
    allowed=set()
    if field=="nguong" and e["comparison"]!="between":
        if not re.fullmatch(NUM+r"\s*"+UNITS,value):return None
        old,err=cmp_parse(re.sub(DATE," ",text),e["variable"],e["aggregation"],with_span=True)
        # Find threshold spans on exact original text, not on date-stripped offsets.
        whole,err2=cmp_parse(text,e["variable"],e["aggregation"],with_span=True)
        if err or err2 or whole[:4]!=old[:4] or whole[:4]!=(e["comparison"],e["threshold"],e["upper"],e["unit"]):return None
        a,b=whole[4:]
        candidate=text[:a]+" "+e["comparison"]+" "+value+" "+text[b:]
        allowed={"threshold","unit"}
    elif field=="so sanh":
        val,err=cmp_parse(value,e["variable"],e["aggregation"],with_span=True)
        old,err2=cmp_parse(text,e["variable"],e["aggregation"],with_span=True)
        if err or err2 or val[4:]!=(0,len(value)) or old[:4]!=(e["comparison"],e["threshold"],e["upper"],e["unit"]):return None
        a,b=old[4:];candidate=text[:a]+" "+value+" "+text[b:];allowed={"comparison","threshold","upper","unit"}
    elif field=="ngay goc":
        matches=list(re.finditer(DATE,text))
        if len(matches)!=1 or not re.fullmatch(DATE,value):return None
        a,b=matches[0].span()
        candidate=text[:a]+value+text[b:]
        allowed={"origin"}
    elif field in ("dia diem","bien"):
        table,key=(PLACES,"place") if field=="dia diem" else (VARS,"variable")
        if e[key] not in table:return None
        if not any(value in aliases for aliases in table.values()):return None
        pat=r"(?<![\w])(?:"+"|".join(re.escape(x) for x in sorted(table[e[key]],key=len,reverse=True))+r")(?![\w])"
        matches=list(re.finditer(pat,text))
        if len(matches)!=1:return None
        a,b=matches[0].span()
        candidate=text[:a]+value+text[b:]
        allowed={key}
    elif field=="thoi han":
        # Exactly one explicit horizon and same aggregate semantics; range
        # dates, weeks or implicit all-days counts cannot be silently shifted.
        if len(list(re.finditer(DATE,text)))!=1 or not re.fullmatch(r"[0-9]{1,2} ngay",value):return None
        pattern=r"\b(?:trong (?:vong )?\d{1,2} ngay|\d{1,2} ngay (?:tiep theo|ke tiep|toi|sap toi|sau do|sau)|ngay mai|ngay hom sau|ngay ke tiep)\b"
        matches=list(re.finditer(pattern,text))
        if len(matches)!=1:return None
        a,b=matches[0].span();candidate=text[:a]+"trong "+value+text[b:];allowed={"horizon"}
    if candidate is None:return None
    revised=parse_question(candidate)
    if revised["status"]!="PARSED":
        # Full rewritten statement is still explicit and may legitimately abstain.
        return candidate
    if any(v!=revised["event"].get(k) for k,v in e.items() if k not in allowed):
        return None
    return candidate

def _dialogue_body(question,replies):
    preview=preview_question(question)
    field_turns={}
    started=0
    def remember(p,i,previous):
        e=p["event"] or {}
        # Preserve origin of explicitly changed fields and disclose composite
        # provenance where the parser could not extract a full earlier event.
        return {k:{"value":v,"turn":field_turns.get(k,started),
                   "kind":"EXPLICIT_CORRECTION" if k in field_turns else "PARSED_FROM_QUESTION",
                   "validated_at_turn":i}
                for k,v in e.items() if v is not None}
    fields=remember(preview,0,{})
    status="READY_TO_CONFIRM" if preview["status"]=="PARSED" else "NOT_READY"
    reason=preview["reason"]
    for i,reply in enumerate(replies,1):
        if _cancel_reply(reply):
            status="CANCELLED";reason="USER_CANCELLED";continue
        # Disallow negative/ambiguous short choices before any folded slot
        # interpretation, including after polite wrappers. Do not revive cancelled
        # state or an older confirmation on an unresolved reply.
        if _raw_prohibition(reply) or _folded_dung_role(reply)=="dung":
            if status!="CANCELLED":status="NOT_READY";reason="SHORT_REPLY_UNRESOLVED"
            continue
        full=_is_full_reply(reply)
        if (status=="CANCELLED" or reason=="SHORT_REPLY_UNRESOLVED") and not full:continue
        rewritten=_short_rewrite(preview,reply)
        if rewritten is None:
            if status!="CANCELLED":status="NOT_READY";reason="SHORT_REPLY_UNRESOLVED"
            continue
        p=preview_question(rewritten)
        if full:
            started=i;field_turns={}
        else:
            old=preview["event"] or {};new=p["event"] or {}
            field=(preview["clarification"] or {}).get("field")
            old_text=norm(preview["question"]);answer=_short_value(reply)
            if not re.search(DATE,old_text) and re.fullmatch(r"(?:ngay goc\s+|moc\s+)?"+DATE,answer):field="origin"
            elif not re.search(r"\b(?:utc|gmt|ict|cet|cest|gio viet nam|gio dia phuong)\b",old_text) and answer in ("utc","gio utc","gmt","gio gmt"):field="timezone"
            elif not find_alias(old_text,PLACES) and len(find_alias(answer,PLACES))==1:field="place"
            elif not find_alias(old_text,VARS) and answer in ("trung binh","binh quan","cao nhat","toi da","thap nhat","toi thieu","nhiet do trung binh","nhiet do cao nhat","nhiet do thap nhat"):field="variable"
            by_field={"date_role":("origin",),"origin":("origin",),"variable":("variable",),
                      "timezone":("timezone",),"place":("place",),"horizon":("horizon","aggregation"),
                      "aggregation":("aggregation","count","count_comparison"),"threshold":("threshold","comparison","unit"),
                      "comparison":("comparison","threshold","upper","unit")}
            correction=re.match(r"(?:doi|sua)\s+(nguong|so sanh|ngay goc|dia diem|bien|thoi han)\b",_correction_text(answer))
            if correction and preview["event"] is not None:
                field={"nguong":"threshold","so sanh":"comparison","ngay goc":"origin","dia diem":"place","bien":"variable","thoi han":"horizon"}[correction[1]]
            for k in by_field.get(field,()):
                # Correction records only supplied fields; derived aggregate,
                # comparison and unit kept from the statement retain origin.
                if correction and k in old and k in new and old[k]==new[k] and k!= {"threshold":"threshold","origin":"origin","place":"place","variable":"variable","horizon":"horizon"}.get(field):continue
                field_turns[k]=i
            for k,v in new.items():
                if k in old and v!=old[k]:field_turns[k]=i
        fields=remember(p,i,fields)
        preview=p
        status="READY_TO_CONFIRM" if p["status"]=="PARSED" else "NOT_READY"
        reason=p["reason"]
    body={"version":DIALOGUE_STATE_VERSION,"initial_question":question,"replies":list(replies),
          "preview":preview,"field_provenance":fields,"status":status,"reason":reason,
          "probability":None,"job":None}
    token=fingerprint(body) if status=="READY_TO_CONFIRM" else None
    body["confirmation_id"]=token
    return {**body,"state_id":fingerprint(body)}

def begin_dialogue(question):
    if type(question) is not str or not 1<=len(question)<=1200:raise ValueError("invalid dialogue text")
    return _dialogue_body(question,[])

def validate_dialogue(state):
    if type(state) is not dict or type(state.get("initial_question")) is not str or not 1<=len(state["initial_question"])<=1200:
        raise ValueError("invalid dialogue")
    replies=state.get("replies")
    if type(replies) is not list or len(replies)>_MAX_DIALOGUE_REPLIES or any(type(t) is not str or not 1<=len(t)<=1200 for t in replies):
        raise ValueError("invalid dialogue replies")
    expected=_dialogue_body(state["initial_question"],replies)
    if state!=expected:raise ValueError("stale or changed dialogue")
    return expected

def dialogue_turn(state,reply):
    current=validate_dialogue(state)
    if type(reply) is not str or not 1<=len(reply)<=1200 or len(current["replies"])>=_MAX_DIALOGUE_REPLIES:
        raise ValueError("invalid or excessive dialogue turn")
    return _dialogue_body(current["initial_question"],current["replies"]+[reply])

def validate_extracted_dialogue_turn(state,reply,extraction):
    """Shadow validator for an untrusted JSON intent extractor (including fixtures).

    Only authoritative text and deterministic dialogue transition can create the
    active preview. A proposed model event is never a probability or execution
    grant, nor can it overwrite an event or resurrect a canceled confirmation.
    Return the new text-derived state even on mismatch, with explicit verdict.
    """
    proposed=dialogue_turn(state,reply)
    expected={"status":proposed["status"],"event":proposed["preview"]["event"] if proposed["status"]=="READY_TO_CONFIRM" else None}
    def typed_match(a,b):
        if type(a) is not type(b):return False
        if isinstance(b,dict):return a.keys()==b.keys() and all(typed_match(a[k],v) for k,v in b.items())
        return a==b
    return {"status":"MATCHED" if typed_match(extraction,expected) else "REJECTED",
            "state":proposed,"authority":"DETERMINISTIC_TEXT_ONLY"}


def review_model_intent(utterance,proposal,*,prior_dialogue=None):
    """Read-only semantic proposal: model output is never an active preview.

    Parse the canonical text structurally, display deltas against a validated
    prior state, and require human review. Do NOT assert semantic grounding,
    source validity, execution permission, or cancellation of the active state.
    The normal deterministic dialogue/confirmation path remains authoritative.
    """
    if type(utterance) is not str or not 1<=len(utterance)<=1200 or not utterance.strip():
        raise ValueError("invalid utterance")
    if type(proposal) is not dict or set(proposal)!={"operation","canonical_question"}:
        raise ValueError("invalid model proposal fields")
    op=proposal["operation"]; canonical=proposal["canonical_question"]
    if type(op) is not str or op not in ("SET","CANCEL","CLARIFY") or type(canonical) is not str or len(canonical)>1200:
        raise ValueError("invalid model proposal values")
    if bool(canonical.strip())!=(op=="SET"):raise ValueError("proposal operation/text mismatch")
    prior=validate_dialogue(prior_dialogue) if prior_dialogue is not None else None
    old=prior["preview"]["event"] if prior is not None else None
    proposed=None; window=None; changes=[]
    if prior is not None and prior["status"]=="CANCELLED":status="BLOCKED_CANCELLED_STATE";reason="ACTIVE_DIALOGUE_CANCELLED"
    elif op=="CANCEL":status="CANCEL_REVIEW" if prior is not None else "CLARIFY";reason="UNTRUSTED_MODEL_CANCEL_NO_STATE_CHANGE"
    elif op=="CLARIFY":status="CLARIFY";reason="MODEL_PROPOSAL_UNRESOLVED"
    else:
        candidate=preview_question(canonical)
        if candidate["status"]!="PARSED":status="CLARIFY";reason=candidate["reason"] or "CANONICAL_PARSE_NOT_SUPPORTED"
        else:
            status="PROPOSAL_REVIEW";reason="CANONICAL_SYNTAX_VALID_SEMANTICS_UNVERIFIED"
            proposed=candidate["event"];window=candidate["target_window"]
            changes=[{"field":k,"before":(old or {}).get(k),"proposed":v} for k,v in sorted(proposed.items()) if (old or {}).get(k)!=v]
    body={"schema":"APE.SemanticIntentReview.v1","utterance":utterance,"proposal":dict(proposal),
          "prior_state_id":prior["state_id"] if prior is not None else None,"prior_event":old,
          "status":status,"reason":reason,"proposed_event":proposed,"target_window":window,"field_deltas":changes,
          "authority":"UNTRUSTED_MODEL_REVIEW_ONLY","semantic_grounding_verified":False,
          "confirmation_id":None,"probability":None,"job":None,"automatic_dispatch":False}
    return {**body,"review_sha256":fingerprint(body)}


SEMANTIC_REVIEW_V2_SCHEMA="APE.SemanticIntentReview.v2"


def review_model_intent_v2(envelope):
    """Explicit opt-in, read-only review of caller-bound prior and literal quotes.

    Offsets are Python Unicode code-point indices [start,end), never UTF-8 bytes
    or UTF-16 units. An exact substring is a display locator, not evidence that
    a semantic field, polarity, token boundary, date role or unit is correct.
    Matching prior IDs establish local consistency, not live-state freshness or
    authorization; the caller must bind the independently observed active state.
    No state transition, confirmation, data lookup or dispatch is performed.
    """
    fields={"schema","utterance","proposal","prior_dialogue","expected_prior_state_id","field_evidence"}
    if type(envelope) is not dict or set(envelope)!=fields or envelope["schema"]!=SEMANTIC_REVIEW_V2_SCHEMA:
        raise ValueError("invalid v2 model intent review envelope")
    utterance=envelope["utterance"];proposal=envelope["proposal"]
    prior=envelope["prior_dialogue"];expected=envelope["expected_prior_state_id"]
    if expected is not None and (type(expected) is not str or not re.fullmatch(r"[0-9a-f]{64}",expected)):
        raise ValueError("invalid expected prior state id")
    # V1 replay compares Python values (True == 1). V2 additionally binds
    # the exact JSON body and canonical replay, so equal-valued typed aliases
    # cannot claim the old state ID or a newly recomputed forged state ID.
    if prior is not None:
        if type(prior) is not dict or type(prior.get("state_id")) is not str:
            raise ValueError("invalid prior state identity")
        supplied=fingerprint({k:x for k,x in prior.items() if k!="state_id"})
        if supplied!=prior["state_id"]:raise ValueError("prior state body hash mismatch")
        replay=validate_dialogue(prior)
        if fingerprint(prior)!=fingerprint(replay):raise ValueError("prior state canonical replay mismatch")
    # V1 is not modified and its result grants no authority.
    body=review_model_intent(utterance,proposal,prior_dialogue=prior)
    body.pop("review_sha256")
    binding=body["prior_state_id"]==expected
    if not binding:
        body.update(status="BLOCKED_STALE_STATE",reason="EXPECTED_PRIOR_STATE_ID_MISMATCH",
                    proposed_event=None,target_window=None,field_deltas=[])
    # The model may propose a syntactically valid canonical event by choosing
    # a missing source role or aggregation itself. When the existing text
    # parser can specifically identify either ambiguity in the actual user
    # question, request clarification instead of displaying a chosen event.
    # This is a narrow negative check, not semantic grounding: unsupported or
    # differently phrased text still follows the untrusted review-only path.
    if body["status"]=="PROPOSAL_REVIEW":
        source=parse_question(utterance)
        if source["status"]=="CLARIFY" and source["reason"] in (
                "ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED","AGGREGATION_REQUIRED"):
            body.update(status="CLARIFY",reason=source["reason"],
                        proposed_event=None,target_window=None,field_deltas=[])
    rows=envelope["field_evidence"]
    if type(rows) is not list or len(rows)>64:raise ValueError("invalid field evidence list")
    expected_fields={x["field"] for x in body["field_deltas"]}
    if body["status"]=="CANCEL_REVIEW":expected_fields={"operation"}
    occurrences={}; checked=[]
    for row in rows:
        if type(row) is not dict or set(row) not in ({"field","quote"},{"field","quote","start","end"}):
            raise ValueError("invalid field evidence row")
        field=row["field"];quote=row["quote"]
        if type(field) is not str or not 1<=len(field)<=80 or type(quote) is not str or not 1<=len(quote)<=1200 or not quote.strip():
            raise ValueError("invalid evidence field or quote")
        occurrences[field]=occurrences.get(field,0)+1
        a=b=None;resolution="MISSING_QUOTE"
        if "start" in row:
            start,end=row["start"],row["end"]
            if type(start) is int and type(end) is int and 0<=start<end<=len(utterance) and utterance[start:end]==quote:
                a,b=start,end;resolution="EXACT_SPAN_ONLY"
            else:resolution="INVALID_OFFSETS"
        else:
            start=utterance.find(quote)
            if start>=0:
                if utterance.find(quote,start+1)>=0:resolution="AMBIGUOUS_QUOTE"
                else:a,b=start,start+len(quote);resolution="EXACT_SPAN_ONLY"
        checked.append({"field":field,"quote":quote,"requested_start":row["start"] if type(row.get("start")) is int else None,
                        "requested_end":row["end"] if type(row.get("end")) is int else None,
                        "start":a,"end":b,"resolution":resolution,"expected_field":field in expected_fields})
    for row in checked:
        if occurrences[row["field"]]>1:row["resolution"]="DUPLICATE_FIELD";row["start"]=row["end"]=None
    located={x["field"] for x in checked if x["resolution"]=="EXACT_SPAN_ONLY" and x["expected_field"]}
    missing=expected_fields-set(occurrences)
    unresolved=expected_fields-located
    extraneous=set(occurrences)-expected_fields
    body.update(schema=SEMANTIC_REVIEW_V2_SCHEMA,expected_prior_state_id=expected,
                prior_state_binding_verified=binding,active_state_freshness_verified=False,
                evidence_span_unit="UNICODE_CODE_POINT_HALF_OPEN",field_evidence=checked,
                expected_evidence_fields=sorted(expected_fields),missing_evidence_fields=sorted(missing),
                unresolved_evidence_fields=sorted(unresolved),extraneous_evidence_fields=sorted(extraneous),
                semantic_review_required_fields=sorted(expected_fields),
                evidence_scope="LITERAL_DISPLAY_ONLY_NOT_SEMANTIC_GROUNDING")
    # Even all located quotations may contradict the rest of the utterance.
    # Never elevate them to semantic verification or a confirmation token.
    if body["status"] in ("PROPOSAL_REVIEW","CANCEL_REVIEW") and (unresolved or extraneous):
        body["reason"]="INCOMPLETE_OR_EXTRANEOUS_LITERAL_EVIDENCE_REVIEW_REQUIRED"
    return {**body,"review_sha256":fingerprint(body)}


def confirm_dialogue(state,confirmation_id,data_dir,job_dir,*,run=True):
    current=validate_dialogue(state)
    if current["status"]!="READY_TO_CONFIRM" or confirmation_id!=current["confirmation_id"]:
        raise ValueError("dialogue not ready or confirmation superseded")
    return confirm_question(current["preview"],data_dir,job_dir,run=run)


def compare(x,op,t,u=None):
    return {">":lambda:x>t,">=":lambda:x>=t,"<":lambda:x<t,"<=":lambda:x<=t,"==":lambda:x==t,"between":lambda:t<=x<=u}[op]()
def label(e,values,origin):
    vals=[values.get(origin+DAY*(i+1)) for i in range(e["horizon"])]
    if any(x is None for x in vals):return None
    op=e["comparison"];t=e["threshold"];u=e["upper"];agg=e["aggregation"]
    if agg=="sum":return int(compare(math.fsum(vals),op,t,u))
    bits=[int(compare(v,op,t,u)) for v in vals]
    if agg=="daily":return bits[0]
    if agg=="count":return int(compare(sum(bits),e["count_comparison"],e["count"]))
    if agg=="consecutive":
        run=longest=0
        for bit in bits:
            run=run+1 if bit else 0;longest=max(longest,run)
        return int(compare(longest,e["count_comparison"],e["count"]))
    raise ValueError("unsupported estimator")
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate JSON key")
        d[k]=v
    return d
def source_data(data_dir,e):
    if e["place"]=="HCMC_ERA5_GRID":
        from .historical_ict_rain import source_data as rain_source
        return rain_source(data_dir,e)
    if e["place"]=="BER" and e["variable"]=="precipitation":
        raise ValueError("BER source precipitation day runs 06-06 UTC, not calendar day")
    root=Path(data_dir);manifest=json.loads((root/"sources.json").read_bytes(),object_pairs_hook=unique)
    if manifest.get("schema")!="APE.P300.C.SourcePack.v2":raise ValueError("unrecognized or retired source pack version; expected v2")
    ent=manifest["sources"][e["place"]]
    family,name,url,license,lag=SOURCES[e["place"]]
    if ent["family"]!=family or ent["source_url"]!=url or ent["lag_days"]!=lag:raise ValueError("source identity differs")
    def pinned(item):
        if Path(item["file"]).name!=item["file"]:raise ValueError("unsafe source path")
        p=root/item["file"]
        if not p.is_file() or sha(p)!=item["sha256"] or p.stat().st_size!=item["bytes"]:raise ValueError("source bytes differ")
        return p
    raw=[pinned(i) for i in ent["raw"]]
    p=pinned(ent["normalized"])
    values={}
    with p.open(encoding="utf8",newline="") as f:
        rows=csv.DictReader(f)
        fields=rows.fieldnames
        if not fields or any(not k or k!=k.strip() for k in fields) or len(fields)!=len(set(fields)):
            raise ValueError("invalid or duplicate normalized header")
        if e["variable"] not in fields or "date" not in fields:raise ValueError("variable missing")
        temps=("temperature_min","temperature_mean","temperature_max")
        if e["place"] in ("BER","DE_BILT") and not all(k in fields for k in (*temps,"precipitation")):
            raise ValueError("source weather identity columns missing")
        for row in rows:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("invalid normalized row width")
            d=D.fromisoformat(row["date"])
            if not FIRST<=d<=D(2024,1,31) or d in values:raise ValueError("invalid normalized chronology")
            if e["place"] in ("BER","DE_BILT"):
                # Check every row and all available pairwise extrema, even for mean/rain asks.
                t=[float(row[k]) if row[k] else None for k in temps]
                if any(v is not None and not math.isfinite(v) for v in t):
                    raise ValueError("nonfinite temperature source value")
                if any(t[i] is not None and t[j] is not None and t[i]>t[j] for i,j in ((0,1),(0,2),(1,2))):
                    raise ValueError("temperature source invariant min<=mean<=max violated")
                rain=float(row["precipitation"]) if row["precipitation"] else None
                if rain is not None and (not math.isfinite(rain) or rain<0):
                    raise ValueError("invalid normalized precipitation (trace must be UNKNOWN)")
            val=row[e["variable"]]
            x=float(val) if val else None
            if x is not None and (not math.isfinite(x) or (e["variable"] in ("solar","precipitation") and x<0)):raise ValueError("invalid normalized value")
            values[d]=x
    return values,p,{"family":family,"name":name,"source_url":url,"license":license,
                     "availability_proxy_days":lag,"normalized":ent["normalized"],"raw":ent["raw"],
                     "availability":"Retrospective latest archive; lag proxy, not verified historical vintage",
                     "normalization":ent["normalization"]}
def iso(d):return d.isoformat()+"T00:00:00Z"
def payload(e,values,source):
    if e["place"]=="HCMC_ERA5_GRID":
        from .historical_ict_rain import payload as rain_payload
        return rain_payload(e,values,source)
    if e["place"]=="BER" and e["variable"]=="precipitation":
        raise ValueError("BER source precipitation day runs 06-06 UTC, not calendar day")
    cutoff=D.fromisoformat(e["origin"]);h=e["horizon"];lag=source["availability_proxy_days"]
    stride=max(14,h)
    # Fixed origins anchored to 2016, disjoint exact target windows. Last query
    # target unresolved deliberately, not read from historical labels.
    dates=[];d=FIRST
    while d<cutoff:
        if d+DAY*(h+lag+1)<cutoff:dates.append(d)
        d+=DAY*stride
    dates.append(cutoff)
    pre=sum(d<D(2020,1,1) for d in dates)
    if pre<24 or len(dates)<=pre:raise ValueError("insufficient chronological history")
    targets=[];obs=[]
    definition="Q2:"+fingerprint({k:v for k,v in e.items() if k!="origin"})
    for i,d in enumerate(dates):
        ident=f"p300q-{d.isoformat()}"
        # origin is midnight beginning of as-of date, target starts following midnight
        start=d+DAY;end=d+DAY*(h+1)
        targets.append({"target_id":ident,"series_id":e["place"],"target_definition":definition,
                        "origin":iso(d),"target_start":iso(start),"target_end":iso(end),
                        "horizon_seconds":(h+1)*86400,"spec":{"kind":"binary"}})
        y=None if d==cutoff else label(e,values,d)
        obs.append({"target_id":ident,"revision_id":"retrospective-archive-v1","label":y,
                    "available_at":iso(end+DAY*lag) if y is not None else None})
    config={"train_origins":pre-8,"development_origins":8,"step_origins":1,"expanding":False,
            "recent_sizes":[8],"max_fit_attempts":1,"candidates":["recent"]}
    prov={"source_url":source["source_url"],"license":source["license"],"timezone":"UTC",
          "availability_basis":f"Retrospective proxy {lag} days after end; no vintage authentication"}
    options={"period_seconds":365*86400,"decay":0.8,"beta_concentration":4.0,
             "fixed_trial_definitions":[],"bounded_count_definitions":[],"composition_rules":{}}
    return {"config":config,"provenance":prov,"targets":targets,"observations":obs,"reconciled_at":iso(cutoff),
            "algorithm_options":options}
def result_base(question,parsed):
    return {"question":question,"status":parsed["status"],"event":parsed["event"],"reason":parsed["reason"],
            "answer_vi":"", "probability":None,"source":None,"job":None,"validation":None,
            "uncertainty":None,"as_of":None,"n":None,"model":None,"mode":"PUBLIC_RETROSPECTIVE_ONLY",
            "formal_gate_advanced":False}
def message_for(reason):
    return {"TIMEZONE_REQUIRED":"Vui lòng xác định UTC.","ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED":"Ghi ro day la ngay goc (moc hoi cuu), hay ngay dau cua khoang dich.",
            "INVALID_NUMERIC_THRESHOLD":"Nguong so khong huu han hoac vuot pham vi tinh toan.",
            "ORIGIN_DATE_REQUIRED":"Vui lòng ghi ngày gốc hồi cứu.",
            "LOCATION_REQUIRED_OR_UNSUPPORTED":"Vui lòng xác định địa điểm được hỗ trợ.",
            "CALENDAR_WINDOW_REQUIRED":"Ghi ngay bat dau va ket thuc UTC, cung ngay goc; tuan/thang lich khong phai so ngay co dinh.",
            "HORIZON_REQUIRED":"Vui lòng xác định số ngày hoặc ngày mai.",
            "AGGREGATION_REQUIRED":"Vui lòng xác định tổng, số ngày, tất cả hay liên tiếp.",
            "UNCONSUMED_SEMANTIC_QUALIFIER":"Vui long viet lai phan dieu kien, thoi gian hoac nguong chua ro; khong the bo qua tu du.",
            "MISSING_OR_MULTIPLE_THRESHOLD":"Vui lòng xác định một ngưỡng, phép so sánh và đơn vị.",
            "PROBABILITY_UNRELIABLE":"Thiếu số ca dương/âm đủ để trả xác suất tham chiếu."}.get(reason,"Không thể trả xác suất có căn cứ trong phạm vi này: "+str(reason)+".")
def ask(question,data_dir,job_dir,*,run=True):
    parsed=parse_question(question);out=result_base(question,parsed);e=parsed["event"]
    if e:
        if e["place"]=="HCMC_ERA5_GRID":
            from .historical_ict_rain import iso as ict_iso
            out["as_of"]=ict_iso(D.fromisoformat(e["origin"]))
        else:out["as_of"]=iso(D.fromisoformat(e["origin"]))
    if parsed["status"]!="PARSED":
        out["answer_vi"]=message_for(parsed["reason"]);return out
    if e["place"]=="BER" and e["variable"]=="precipitation":
        out.update(status="ABSTAIN",reason="SOURCE_DAY_MISMATCH",
                   answer_vi="MeteoSwiss ghi mưa BER theo ngày đo 06:00–06:00 UTC, không phải ngày 00:00–24:00 UTC. Chưa có dữ liệu phù hợp cho câu hỏi này.")
        return out
    try: values,raw,source=source_data(data_dir,e)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        out.update(status="ABSTAIN",reason="SOURCE_UNAVAILABLE_OR_INVALID",answer_vi="Thiếu dữ liệu đã kiểm chứng: "+str(exc)[:160]);return out
    out["source"]=source
    try:p=payload(e,values,source)
    except ValueError as exc:
        out.update(status="ABSTAIN",reason="INSUFFICIENT_HISTORY",answer_vi=str(exc));return out
    rain=e["place"]=="HCMC_ERA5_GRID"
    registry=seal_source({"semantics":{"source_family":source["family"],"dataset_id":source["name"],"cohort_id":"P420-E ICT weekly retrospective" if rain else "P300-C retrospective",
       "target_definition":p["targets"][0]["target_definition"],"units":"binary event","timezone":"ICT" if rain else "UTC",
       "revision_policy":"single latest archive, not PIT","availability_basis":p["provenance"]["availability_basis"],
       "frequency":"weekly Monday–Sunday ICT" if rain else "daily windows","transformation_id":fingerprint({"version":VERSION,"event":e,"normalization":source["normalization"],**({"revision":source["revision"],"manifest_sha256":source["manifest_sha256"]} if rain else {})})},
       "source_url":source["source_url"],"license":source["license"],"snapshot_sha256":sha(raw),"snapshot_bytes":raw.stat().st_size,
       "format":"CSV","adapter":"P420-E normalized ERA5 preceding-hour grid" if rain else "P300-C normalized archive","published_at":None,
       "availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":source["availability"],"retention":"ALLOWED"})
    b=source_binding(p,source_url=source["source_url"],license=source["license"],raw_path=raw,raw_sha256=sha(raw),
                     raw_size=raw.stat().st_size,reference=source["reference"] if rain else "P300-C frozen source pack",registry_record=registry)
    items=[{"name":"question","payload":p,"source":b,"seconds":60,"dependencies":[],"scope":"PUBLIC_HISTORICAL"}]
    budget={"jobs":1,"fits":2*len(p["targets"]),"seconds":60}
    job_id=fingerprint({"event":e,"payload":p,"source":source,"code":code_fingerprint(),"budget":budget})
    directory=Path(job_dir);ledger=directory/(job_id+".sqlite")
    out["job"]={"job_id":job_id,"ledger_path":str(ledger),"checkpoint":None,"receipt_id":None}
    if not ledger.exists():
        if not run:
            out.update(status="READY",reason=None,answer_vi="Sẵn sàng tạo một job hồi cứu có ngân sách.");return out
        directory.mkdir(parents=True,exist_ok=True)
        try: cp=supervisor.initialize_technical(ledger,items,budget,raw_paths={"question":raw})
        except FileExistsError:
            # Another submit owns initialization. Never replay an uncertain START.
            cp=supervisor.read_checkpoint(ledger)
    else:cp=supervisor.read_checkpoint(ledger)
    from .research_benchmark_jobs_v1 import prepare_jobs
    expected=prepare_jobs(items,budget)["batch_sha256"]
    if cp["batch_sha256"]!=expected:raise ValueError("existing job batch mismatch")
    if run and cp["status"]=="READY":
        try:cp=supervisor.run_next(ledger,expected_checkpoint_sha256=cp["checkpoint_sha256"])
        except ValueError:cp=supervisor.read_checkpoint(ledger)
    out["job"]["checkpoint"]=cp
    if cp["status"]!="COMPLETE":
        status=cp["status"] if cp["status"] in ("READY","RUNNING") else "ABSTAIN"
        out.update(status=status,reason=cp["status"],answer_vi="Job chưa có receipt hoàn chỉnh: "+cp["status"]);return out
    receipts=supervisor.read_receipts(ledger)
    if len(receipts)!=1:raise ValueError("job receipt count")
    receipt=next(iter(receipts.values()));out["job"]["receipt_id"]=receipt["receipt_id"]
    report=receipt["result"]
    latest=report["issuances"][-1]
    if dt.datetime.fromisoformat(latest["source"]["target"]["origin"])!=dt.datetime.fromisoformat(out["as_of"]):raise ValueError("query target receipt mismatch")
    pred=latest["forecasts"][0]["prediction"]
    train=latest["source"]["train"]
    n=len(train);k=sum(x["label"] for x in train)
    out["n"]=n;out["model"]="empirical"
    valid=[r for r in report["paired_rows"] if r["paired"]]
    baseline=statistics.mean(r["baseline_loss"] for r in valid) if valid else None
    candidate=statistics.mean(r["candidate_loss"] for r in valid) if valid else None
    out["validation"]={"paired_n":len(valid),"baseline_brier":baseline,"recent_brier":candidate,
       "adverse_recent":sum(r["candidate_loss"]>r["baseline_loss"] for r in valid),"run_sha256":report["run_sha256"],
       "query_label_used":False,"train_positive":k,"train_negative":n-k,"mode":"rolling chronological public retrospective; no promotion"}
    if n<20 or k<3 or n-k<3 or pred["distribution"] is None or not valid:
        out.update(status="ABSTAIN",reason="PROBABILITY_UNRELIABLE",answer_vi=message_for("PROBABILITY_UNRELIABLE"));return out
    prob=pred["distribution"]["p"]
    direct=(k+1)/(n+2)
    if not math.isclose(prob,direct,abs_tol=1e-12):raise ValueError("direct comparator mismatch")
    from .probability_question_v1 import wilson
    out.update(status="BASELINE",reason=None,probability=prob,
         uncertainty={"descriptive_wilson_95":wilson(k,n),"warning":"IID descriptive only; time dependence may invalidate nominal coverage"},
         answer_vi=f"Tham chiếu hồi cứu ({out['as_of'][:10]} UTC): {prob:.1%} ({k}/{n} ca dương, làm trơn Beta(1,1)). "
                   f"Kiểm nghiệm {len(valid)} ca ghép cặp, Brier baseline {baseline:.4f}, recent {candidate:.4f}; chưa nâng mô hình. "
                   f"Nguồn {source['name']}, độ trễ giả định {source['availability_proxy_days']} ngày, không xác nhận dữ liệu có sẵn tại thời điểm cũ. Không phải dự báo hiện tại.")
    if rain:
        out["answer_vi"]=(f"Tham chiếu hồi cứu ({e['origin']} ICT) cho tuần thứ Hai–Chủ nhật: {prob:.1%} ({k}/{n} ca dương, Beta(1,1)). "
                         f"Nguồn ô lưới ERA5 10.75,106.75, không phải trạm hoặc toàn thành phố. Độ trễ giả định {source['availability_proxy_days']} ngày; không xác nhận vintage/PIT. Không đọc nhãn tuần đích, không phải dự báo hiện tại.")
    return out
def main(argv=None):
    p=argparse.ArgumentParser(description="APE V2 retrospective question evaluator")
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--question");choice.add_argument("--preview-in");choice.add_argument("--dialogue-in");choice.add_argument("--model-intent-review-in")
    p.add_argument("--data-dir");p.add_argument("--job-dir")
    p.add_argument("--out",required=True);p.add_argument("--read-only",action="store_true")
    action=p.add_mutually_exclusive_group()
    action.add_argument("--preview-only",action="store_true")
    action.add_argument("--clarify-choice")
    action.add_argument("--revised-question")
    action.add_argument("--confirm-preview",action="store_true")
    action.add_argument("--dialogue-start",action="store_true")
    action.add_argument("--reply")
    action.add_argument("--confirm-dialogue")
    a=p.parse_args(argv)
    if a.model_intent_review_in:
        if a.data_dir or a.job_dir or a.read_only or any((a.preview_only,a.clarify_choice,a.revised_question,a.confirm_preview,a.dialogue_start,a.reply,a.confirm_dialogue)):
            p.error("model intent review is isolated and read-only")
        envelope=json.loads(Path(a.model_intent_review_in).read_bytes(),object_pairs_hook=unique)
        if type(envelope) is dict and envelope.get("schema")==SEMANTIC_REVIEW_V2_SCHEMA:
            if any(x is not None for x in (a.data_dir,a.job_dir,a.clarify_choice,a.revised_question,a.reply,a.confirm_dialogue)):
                p.error("v2 model intent review requires an isolated invocation")
            r=review_model_intent_v2(envelope)
        else:
            if type(envelope) is not dict or set(envelope)!={"utterance","proposal","prior_dialogue"}:p.error("invalid model intent review envelope")
            r=review_model_intent(envelope["utterance"],envelope["proposal"],prior_dialogue=envelope["prior_dialogue"])
    elif a.dialogue_in:
        if a.reply is None and a.confirm_dialogue is None:p.error("--dialogue-in requires explicit reply or confirmation ID")
        prior=json.loads(Path(a.dialogue_in).read_bytes(),object_pairs_hook=unique)
        if a.reply is not None:r=dialogue_turn(prior,a.reply)
        else:
            if not a.data_dir or not a.job_dir:p.error("confirmation requires source and job directories")
            r=confirm_dialogue(prior,a.confirm_dialogue,a.data_dir,a.job_dir,run=not a.read_only)
    elif a.reply is not None or a.confirm_dialogue is not None:p.error("requires --dialogue-in")
    elif a.dialogue_start:
        if a.question is None:p.error("--dialogue-start requires --question")
        r=begin_dialogue(a.question)
    elif a.preview_in:
        if a.preview_only or not (a.clarify_choice is not None or a.revised_question is not None or a.confirm_preview):
            p.error("--preview-in requires explicit clarification or confirmation")
        prior=json.loads(Path(a.preview_in).read_bytes(),object_pairs_hook=unique)
        if a.confirm_preview:
            if not a.data_dir or not a.job_dir:p.error("confirmation requires source and job directories")
            r=confirm_question(prior,a.data_dir,a.job_dir,run=not a.read_only)
        else:r=clarify_question(prior,choice_id=a.clarify_choice,revised_question=a.revised_question)
    elif a.preview_only:r=preview_question(a.question)
    else:
        if a.clarify_choice is not None or a.revised_question is not None or a.confirm_preview:p.error("requires --preview-in")
        if not a.data_dir or not a.job_dir:p.error("evaluation requires source and job directories")
        r=ask(a.question,a.data_dir,a.job_dir,run=not a.read_only)
    with Path(a.out).open("x",encoding="utf8") as f:json.dump(r,f,ensure_ascii=False,allow_nan=False,indent=2)
    print(r["status"])
if __name__=="__main__":main()

