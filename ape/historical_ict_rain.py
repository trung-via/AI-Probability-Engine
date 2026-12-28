"""Retrospective ERA5 grid (not station), explicit ICT week. No network."""
import csv
import datetime as dt
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from .core import fingerprint

VERSION="APE.P420.ICTRainSourcePack.v1"
PLACE="HCMC_ERA5_GRID"
LAG=120
DAY=dt.timedelta(days=1)
ICT=dt.timezone(dt.timedelta(hours=7))
UTC=dt.timezone.utc
FAMILY="ERA5_OPEN_METEO"
NAME="ERA5 grid 10.75,106.75 (11 m; not station or citywide)"
URL="https://archive-api.open-meteo.com/v1/archive"
LICENSE="CC BY 4.0: ERA5 Copernicus/Open-Meteo historical weather attribution"
# Exact retained Reality-31 development-only snapshot, not held archive.
ORIGINAL_SHA="af15738906baae4990e0a665956b866bc79bdca58fee70f2c915c1f73cb97b5e"
ORIGINAL_BYTES=1052598
FIRST=dt.date(2014,1,1)
LAST=dt.date(2018,12,31)
REFERENCE="https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8159134638"
NORMALIZATION="preceding-hour accumulation; ICT 00:00–24:00; exactly 24 known hours else unknown; no gap fill"
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError("duplicate source metadata key")
        out[k]=v
    return out
def iso(d):
    return dt.datetime.combine(d,dt.time(0),tzinfo=ICT).astimezone(UTC).isoformat().replace("+00:00","Z")
def validate_event(e):
    expect={"place":PLACE,"variable":"precipitation","aggregation":"count","horizon":7,
            "comparison":">=","threshold":1.0,"upper":None,"count_comparison":">=","count":3,
            "timezone":"ICT","unit":"mm","condition":None}
    if not isinstance(e,dict) or set(e)!=(set(expect)|{"origin"}) or any(e[k]!=v for k,v in expect.items()):
        raise ValueError("ICT grid/week identity unsupported")
    d=dt.date.fromisoformat(e["origin"])
    if d.weekday()!=6 or not dt.date(2019,1,1)<=d<=dt.date(2023,12,24):
        raise ValueError("historical Sunday cutoff required")
    return d
def _parse_raw(raw):
    # Immutable known source: actual historical source ends before any allowed query cutoff.
    if raw.stat().st_size!=ORIGINAL_BYTES or sha(raw)!=ORIGINAL_SHA:
        raise ValueError("unrecognized original ERA5 development source bytes")
    j=json.loads(raw.read_bytes(),object_pairs_hook=_unique,parse_float=Decimal)
    if (j["latitude"],j["longitude"],j["elevation"],j["timezone"],j["utc_offset_seconds"])!=(Decimal("10.75"),Decimal("106.75"),Decimal("11.0"),"GMT",0):
        raise ValueError("ERA5 grid identity differs")
    if j["hourly_units"]!={"time":"iso8601","rain":"mm"}:raise ValueError("rain units invalid")
    ts=j["hourly"]["time"];vs=j["hourly"]["rain"]
    if len(ts)!=43848 or len(vs)!=len(ts) or ts[0]!="2013-12-31T00:00" or ts[-1]!="2018-12-31T23:00":
        raise ValueError("original coverage differs")
    rows={};prev=None
    for s,v in zip(ts,vs):
        t=dt.datetime.fromisoformat(s).replace(tzinfo=UTC)
        if t.minute or t.second or (prev is not None and t-prev!=dt.timedelta(hours=1)):
            raise ValueError("hourly chronology differs")
        prev=t
        if v is not None and (type(v) not in (Decimal,int) or not Decimal(v).is_finite() or v<0):raise ValueError("invalid rain measure")
        rows[t]=None if v is None else Decimal(v)
    return rows
def _days(rows):
    result=[]
    d=FIRST
    while d<=LAST:
        midnight=dt.datetime.combine(d,dt.time(),tzinfo=ICT)
        endpoints=[(midnight+dt.timedelta(hours=i)).astimezone(UTC) for i in range(1,25)]
        vals=[rows.get(t) for t in endpoints]
        count=sum(v is not None for v in vals)
        result.append((str(d),str(sum(vals)) if count==24 else "",str(count),endpoints[0].isoformat(),endpoints[-1].isoformat()))
        d+=DAY
    return result
def materialize(raw_path,root):
    """One local historical source pack only; exact pre1, query bytes absent."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    raw=Path(raw_path);days=_days(_parse_raw(raw))
    saved=root/"rain-era5-pre1.json"
    with saved.open("xb") as f:f.write(raw.read_bytes())
    norm=root/"rain-era5-daily.csv"
    with norm.open("x",encoding="utf-8",newline="") as f:
        w=csv.writer(f,lineterminator="\n")
        w.writerow(("date","sum_mm","known_hours","first_end_utc","last_end_utc"));w.writerows(days)
    body={"schema":VERSION,"source_family":FAMILY,"name":NAME,"source_url":URL,"license":LICENSE,
          "revision":"REAL31-pre1-latest-archive","timezone":"ICT","coordinate":[10.75,106.75],"elevation_m":11,
          "coverage":[str(FIRST),str(LAST)],"availability_proxy_days":LAG,"normalization":NORMALIZATION,
          "reference":REFERENCE,"raw":{"file":saved.name,"sha256":sha(saved),"bytes":saved.stat().st_size},
          "normalized":{"file":norm.name,"sha256":sha(norm),"bytes":norm.stat().st_size}}
    manifest={**body,"manifest_sha256":fingerprint(body)}
    with (root/"rain-source.json").open("x",encoding="utf-8") as f:json.dump(manifest,f,sort_keys=True,allow_nan=False)
    return manifest
def source_data(root,e):
    cutoff=validate_event(e)
    root=Path(root);m=json.loads((root/"rain-source.json").read_bytes(),object_pairs_hook=_unique)
    body={k:v for k,v in m.items() if k!="manifest_sha256"}
    if set(body)!={"schema","source_family","name","source_url","license","revision","timezone","coordinate","elevation_m","coverage","availability_proxy_days","normalization","reference","raw","normalized"} or fingerprint(body)!=m["manifest_sha256"]:
        raise ValueError("source pack manifest differs")
    expected={"schema":VERSION,"source_family":FAMILY,"name":NAME,"source_url":URL,"license":LICENSE,
              "revision":"REAL31-pre1-latest-archive","timezone":"ICT","coordinate":[10.75,106.75],"elevation_m":11,
              "coverage":[str(FIRST),str(LAST)],"availability_proxy_days":LAG,"normalization":NORMALIZATION,"reference":REFERENCE}
    if any(m[k]!=v for k,v in expected.items()):raise ValueError("source scope or revision differs")
    # Reject out-of-vintage pack before opening original/normalized values.
    mature_end=LAST+DAY*(1+LAG)
    if cutoff<mature_end or (cutoff-mature_end).days>28:
        raise ValueError("source coverage stale or not mature at cutoff")
    def pin(item):
        if set(item)!={"file","sha256","bytes"} or Path(item["file"]).name!=item["file"]:
            raise ValueError("invalid source path")
        p=root/item["file"]
        if p.stat().st_size!=item["bytes"] or sha(p)!=item["sha256"]:raise ValueError("pinned source bytes differ")
        return p
    raw=pin(m["raw"]);norm=pin(m["normalized"])
    exact=_days(_parse_raw(raw))
    with norm.open(encoding="utf-8",newline="") as f:
        rr=csv.reader(f)
        if next(rr,None)!=["date","sum_mm","known_hours","first_end_utc","last_end_utc"] or [tuple(x) for x in rr]!=exact:
            raise ValueError("normalized days not derived from exact raw")
    vals={dt.date.fromisoformat(row[0]):float(row[1]) if row[1] else None for row in exact}
    source={"family":FAMILY,"name":NAME,"source_url":URL,"license":LICENSE,
            "availability_proxy_days":LAG,"normalized":m["normalized"],"raw":[m["raw"]],
            "availability":"retrospective latest archive; 120 days after full week end, not authenticated historical vintage",
            "normalization":NORMALIZATION,"timezone":"ICT","grid_coordinate":m["coordinate"],"coverage":m["coverage"],
            "revision":m["revision"],"manifest_sha256":m["manifest_sha256"],"reference":REFERENCE}
    return vals,norm,source
def payload(e,values,source):
    cutoff=validate_event(e)
    if source["timezone"]!="ICT" or source["family"]!=FAMILY or source["availability_proxy_days"]!=LAG:raise ValueError("source clock differs")
    # Sunday origin, full following Mon-Sun week; UTC timestamps retain ICT boundaries.
    origin=FIRST+DAY*((6-FIRST.weekday())%7);last=dt.date.fromisoformat(source["coverage"][1])
    history=[]
    while origin+DAY*7<=last and origin+DAY*(8+LAG)<=cutoff:
        history.append(origin);origin+=DAY*7
    if len(history)<100:raise ValueError("insufficient weekly history")
    dates=history+[cutoff]
    targets=[];obs=[]
    definition="Q2:"+fingerprint({k:v for k,v in e.items() if k!="origin"})
    for d in dates:
        tid="p420ict-"+str(d);end=d+DAY*8
        targets.append({"target_id":tid,"series_id":PLACE,"target_definition":definition,"origin":iso(d),
          "target_start":iso(d+DAY),"target_end":iso(end),"horizon_seconds":8*86400,"spec":{"kind":"binary"}})
        # No access to data for the target week; only mature prior observations.
        if d==cutoff:y=None
        else:
            days=[values.get(d+DAY*i) for i in range(1,8)]
            y=None if any(v is None for v in days) else int(sum(v>=1 for v in days)>=3)
        obs.append({"target_id":tid,"revision_id":source["revision"],"label":y,"available_at":iso(end+DAY*LAG) if y is not None else None})
    config={"train_origins":156,"development_origins":12,"step_origins":1,"expanding":False,"recent_sizes":[8],"max_fit_attempts":1,"candidates":["recent"]}
    prov={"source_url":source["source_url"],"license":source["license"],"timezone":"ICT",
          "availability_basis":"Retrospective proxy 120 days after complete ICT week; no vintage authentication"}
    options={"period_seconds":364*86400,"decay":0.8,"beta_concentration":4.0,"fixed_trial_definitions":[],"bounded_count_definitions":[],"composition_rules":{}}
    return {"config":config,"provenance":prov,"targets":targets,"observations":obs,"reconciled_at":iso(cutoff),"algorithm_options":options}
