"""Verified local real-data adapters and a frozen public retrospective consumer.

Raw-file integrity and time metadata are distinct from source authenticity.
POWER is latest-vintage data; its lag is an explicit retrospective proxy.
"""
from datetime import date, datetime, timedelta, timezone
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import csv
import hashlib
import io
import math

from .core import canonical_json, fingerprint, parse_json, timestamp, code_fingerprint
from .forecast_contract import fields, identifier, digest, number, target
from .validation import _utc, FeatureRevision, Sample
from .features import FeatureRecord, FeatureSpec, build_causal_features
from .walk_forward import config, dataset, issue_forecasts, reconcile_issued, summarize_pairs
from .mathematics import quantile_forecast_metrics, weighted_interval_score, paired_block_bootstrap
from .research_memory import seal_exploratory_receipt, verify_exploratory_receipt

VERSION = "APE.RealDataAdapter.v3"
MAX_RAW = 16 * 1024 * 1024
MAX_ROWS = 100000
POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
POWER_SERIES = "NASA_POWER_HCMC_106.7_10.8_UTC"
POWER_PARAMETER = "ALLSKY_SFC_SW_DWN"
POWER_LICENSE = "CC-BY-4.0; NASA Langley POWER attribution"
POWER_LICENSE_URL = "https://github.com/awslabs/open-data-registry/blob/main/datasets/nasa-power.yaml"
POWER_BASIS = "Latest NASA POWER vintage; retrospective assumed 90 days after UTC day end; not historical release evidence"
POWER_PRE = (date(2018, 1, 1), date(2023, 12, 31))
POWER_HELD = (date(2024, 1, 1), date(2024, 12, 29))
SHAPE = {"kind": "quantile", "levels": [.1, .5, .9]}
CANDIDATE = "development_recent"
CONFIG = {"train_origins": 261, "development_origins": 52,
          "expanding": False, "step_origins": 1,
          "recent_sizes": [26, 52, 104], "max_fit_attempts": 3,
          "candidates": [CANDIDATE]}
ROW_FIELDS = ("series_id", "event_at", "published_at", "available_at",
              "revision_id", "value")
MANIFEST_FIELDS = ("version", "source_url", "license", "license_url",
                   "timezone", "availability_mode", "availability_basis",
                   "retrieved_at", "raw_sha256", "raw_size", "parser")

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def read_raw(path):
    with Path(path).open("rb") as f:
        return f.read(MAX_RAW + 1)

def validate_manifest(manifest, raw):
    fields(manifest, MANIFEST_FIELDS)
    if manifest["version"] != VERSION or manifest["parser"] not in ("csv", "json", "power_daily_json"):
        raise ValueError("unsupported adapter version/parser")
    for k in ("source_url", "license", "license_url", "timezone", "availability_basis"):
        identifier(manifest[k])
    if manifest["availability_mode"] not in ("ACTUAL_PUBLISHED", "RETROSPECTIVE_PROXY"):
        raise ValueError("explicit availability mode required")
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RAW:
        raise ValueError("bounded exact raw bytes required")
    if type(manifest["raw_size"]) is not int or manifest["raw_size"] != len(raw) or digest(manifest["raw_sha256"]) != sha(raw):
        raise ValueError("raw source size or digest mismatch")
    # Never infer an observation vintage from retrieval time.
    _utc(manifest["retrieved_at"])
    return parse_json(canonical_json(manifest))

def event_time(value, zone):
    t = timestamp(value)
    # Explicit-offset data retains the supplied offsets, but does not claim
    # compliance with a named DST jurisdiction. Named zones fail closed if
    # the environment lacks tzdb. UTC is independent of tzdb.
    if zone == "UTC":
        if t.utcoffset() != timedelta(0):
            raise ValueError("UTC source requires zero event offset")
    elif zone != "OFFSET_EXPLICIT":
        try:
            named = ZoneInfo(zone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("IANA source zone unavailable; no DST inference") from exc
        local = t.astimezone(named)
        if local.replace(tzinfo=None) != t.replace(tzinfo=None) or local.utcoffset() != t.utcoffset():
            raise ValueError("event wall time or offset conflicts with source timezone")
    return _utc(value)

def normalize_rows(rows, manifest):
    if type(rows) is not list or len(rows) > MAX_ROWS:
        raise ValueError("bounded source rows required")
    result, keys, avail_keys = [], set(), set()
    for row in rows:
        fields(row, ROW_FIELDS)
        series, revision = identifier(row["series_id"]), identifier(row["revision_id"])
        e = event_time(row["event_at"], manifest["timezone"])
        pub = None if row["published_at"] is None else _utc(row["published_at"])
        av = None if row["available_at"] is None else _utc(row["available_at"])
        val = None if row["value"] is None else number(row["value"])
        if av is not None and not e <= av <= _utc(manifest["retrieved_at"]):
            raise ValueError("invalid event/availability/retrieval chronology")
        if pub is not None and (av is None or not e <= pub <= av):
            raise ValueError("invalid publication chronology")
        if val is not None and av is None:
            raise ValueError("known value needs availability")
        if manifest["availability_mode"] == "ACTUAL_PUBLISHED" and av is not None and pub is None:
            raise ValueError("actual availability needs explicit publication")
        k = (series, e, revision)
        ak = (series, e, av)
        if k in keys or av is not None and ak in avail_keys:
            raise ValueError("duplicate revision or ambiguous equal-time revision")
        keys.add(k)
        if av is not None:
            avail_keys.add(ak)
        result.append({"series_id":series, "revision_id":revision, "event_at":e,
                       "event_at_source":row["event_at"], "published_at":pub,
                       "published_at_source":row["published_at"], "available_at":av,
                       "available_at_source":row["available_at"], "value":val,
                       "status":"UNKNOWN" if val is None else "KNOWN",
                       "source_sha256":manifest["raw_sha256"], "timezone":manifest["timezone"],
                       "availability_mode":manifest["availability_mode"]})
    return sorted(result, key=lambda r: (r["series_id"],r["event_at"],r["available_at"] or "",r["revision_id"]))

def _standard_rows(raw, parser):
    text = raw.decode("utf-8-sig")
    if parser == "json":
        return parse_json(text)
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None or len(reader.fieldnames) != len(ROW_FIELDS) or set(reader.fieldnames) != set(ROW_FIELDS):
        raise ValueError("unexpected or duplicate CSV headers")
    rows=[]
    for row in reader:
        if None in row or any(v is None for v in row.values()):
            raise ValueError("invalid CSV row width")
        for k in ("published_at","available_at"):
            row[k]=row[k] or None
        # Distinguish an explicit empty value from numeric 0. Strict JSON
        # numeric parser rejects nonfinite and arbitrary textual sentinels.
        row["value"]=None if row["value"]=="" else parse_json(row["value"])
        rows.append(row)
        if len(rows)>MAX_ROWS:
            raise ValueError("too many CSV rows")
    return rows

def stamp(value):
    return value.isoformat().replace("+00:00","Z")

def midnight(day):
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)

def power_source_url(first,last):
    return (POWER_URL + "?parameters=ALLSKY_SFC_SW_DWN&community=RE&longitude=106.7"
            "&latitude=10.8&start=" + first.strftime("%Y%m%d") + "&end=" + last.strftime("%Y%m%d")
            + "&format=JSON&time-standard=UTC")

def power_manifest(raw, first, last, retrieved_at):
    return {"version":VERSION,"source_url":power_source_url(first,last),
            "license":POWER_LICENSE,"license_url":POWER_LICENSE_URL,"timezone":"UTC",
            "availability_mode":"RETROSPECTIVE_PROXY","availability_basis":POWER_BASIS,
            "retrieved_at":retrieved_at,"raw_sha256":sha(raw),"raw_size":len(raw),"parser":"power_daily_json"}

def _power_rows(raw, manifest):
    if (manifest["timezone"],manifest["availability_mode"],manifest["availability_basis"],manifest["license"],manifest["license_url"]) != (
            "UTC","RETROSPECTIVE_PROXY",POWER_BASIS,POWER_LICENSE,POWER_LICENSE_URL):
        raise ValueError("POWER source is explicitly latest-vintage proxy with citation")
    span = next((s for s in (POWER_PRE, POWER_HELD) if manifest["source_url"]==power_source_url(*s)),None)
    if span is None:
        raise ValueError("unregistered POWER source scope")
    obj=parse_json(raw.decode("utf-8-sig"))
    try:
        coords=obj["geometry"]["coordinates"]
        header=obj["header"]
        vals=obj["properties"]["parameter"][POWER_PARAMETER]
        units=obj["parameters"][POWER_PARAMETER]["units"]
        fill=header["fill_value"]
    except (KeyError,TypeError) as exc:
        raise ValueError("invalid POWER source schema") from exc
    if (type(coords) is not list or len(coords)<2 or number(coords[0])!=106.7 or number(coords[1])!=10.8
            or header.get("time_standard")!="UTC" or units!="kW-hr/m^2/day"
            or number(fill)!=-999.0 or type(vals) is not dict):
        raise ValueError("POWER coordinates/time/units/fill mismatch")
    rows=[]
    for k,v in vals.items():
        if type(k) is not str or len(k)!=8 or not k.isascii() or not k.isdigit():
            raise ValueError("invalid POWER date")
        d=date(int(k[:4]),int(k[4:6]),int(k[6:]))
        if not span[0]<=d<=span[1]:
            raise ValueError("POWER record outside requested scope")
        n=number(v)
        if n!=fill and n<0:
            raise ValueError("negative solar irradiance")
        end=midnight(d+timedelta(days=1))
        rows.append({"series_id":POWER_SERIES,"event_at":stamp(end),"published_at":None,
                     "available_at":stamp(end+timedelta(days=90)),
                     "revision_id":"latest-snapshot:"+k,"value":None if n==fill else n})
    return rows

def ingest(raw, manifest):
    m=validate_manifest(manifest,raw)
    rows=_power_rows(raw,m) if m["parser"]=="power_daily_json" else _standard_rows(raw,m["parser"])
    records=normalize_rows(rows,m)
    body={"version":VERSION,"manifest":m,"records":records,
          "record_count":len(records),"unknown_count":sum(r["status"]=="UNKNOWN" for r in records),
          "integrity_scope":"EXACT_RAW_LOCAL_BYTES_NOT_REMOTE_AUTHENTICATION"}
    return {**body,"snapshot_sha256":fingerprint(body)}

def verify_snapshot(snapshot):
    fields(snapshot, ("version","manifest","records","record_count","unknown_count",
                      "integrity_scope","snapshot_sha256"))
    if (snapshot["version"]!=VERSION or snapshot["integrity_scope"]!="EXACT_RAW_LOCAL_BYTES_NOT_REMOTE_AUTHENTICATION"
            or digest(snapshot["snapshot_sha256"])!=fingerprint({k:v for k,v in snapshot.items() if k!="snapshot_sha256"})):
        raise ValueError("snapshot integrity mismatch")
    m=snapshot["manifest"]
    fields(m,MANIFEST_FIELDS)
    if m["version"]!=VERSION or m["availability_mode"] not in ("ACTUAL_PUBLISHED","RETROSPECTIVE_PROXY"):
        raise ValueError("invalid snapshot manifest")
    digest(m["raw_sha256"])
    if type(snapshot["records"]) is not list or len(snapshot["records"])>MAX_ROWS:
        raise ValueError("invalid snapshot rows")
    text_rows=[]
    for r in snapshot["records"]:
        fields(r, ("series_id","revision_id","event_at","event_at_source","published_at",
                   "published_at_source","available_at","available_at_source","value",
                   "status","source_sha256","timezone","availability_mode"))
        text_rows.append({"series_id":r["series_id"],"revision_id":r["revision_id"],
                          "event_at":r["event_at_source"],"published_at":r["published_at_source"],
                          "available_at":r["available_at_source"],"value":r["value"]})
    if (normalize_rows(text_rows,m)!=snapshot["records"] or
        type(snapshot["record_count"]) is not int or snapshot["record_count"]!=len(text_rows) or
        type(snapshot["unknown_count"]) is not int or snapshot["unknown_count"]!=sum(r["value"] is None for r in text_rows)):
        raise ValueError("snapshot normalized rows/count mismatch")
    # Structural verification only; CLI always reopens raw bytes using ingest.
    return snapshot

def visible(records, cutoff, *, inclusive=True):
    """Select newest available revision including explicit null tombstones."""
    cut=_utc(cutoff); chosen={}; seen=set(); times=set()
    for r in records:
        key=(r["series_id"],r["event_at"])
        revision=(*key,r["revision_id"])
        av=r["available_at"]
        if revision in seen or av is not None and (*key,av) in times:
            raise ValueError("duplicate or ambiguous revision across sources")
        seen.add(revision)
        if av is None:
            continue
        times.add((*key,av))
        if av>cut or av==cut and not inclusive:
            continue
        if key not in chosen or av>chosen[key]["available_at"]:
            chosen[key]=r
    return [chosen[k] for k in sorted(chosen)]

def _dates(first,last,step):
    while first<=last:
        yield first
        first+=timedelta(days=step)

def week_targets(first,last):
    result=[]
    for d in _dates(first,last,7):
        start=midnight(d);end=start+timedelta(days=7);origin=start-timedelta(seconds=1)
        result.append(target({"target_id":POWER_SERIES+":"+d.isoformat(),"series_id":POWER_SERIES,
                     "target_definition":"UTC full-week mean daily ALLSKY_SFC_SW_DWN kWh/m2/day",
                     "origin":stamp(origin),"target_start":stamp(start),"target_end":stamp(end),
                     "horizon_seconds":604801,"spec":SHAPE}))
    return result

def weekly_observations(records,targets,cutoff):
    selected=visible(records,cutoff)
    by={(r["series_id"],r["event_at"]):r for r in selected}
    obs=[];coverage=[]
    for t in targets:
        d=timestamp(t["target_start"])
        days=[by.get((t["series_id"],_utc(stamp(d+timedelta(days=i))))) for i in range(1,8)]
        missing=sum(r is None for r in days)
        unknown=sum(r is not None and r["value"] is None for r in days)
        coverage.append({"target_id":t["target_id"],"missing_days":missing,"explicit_unknown_days":unknown,
                         "eligible":missing==unknown==0})
        if missing:
            continue
        obs.append({"target_id":t["target_id"],"revision_id":fingerprint(days),
                    "available_at":max(r["available_at"] for r in days),
                    "label":None if unknown else math.fsum(r["value"]/7 for r in days)})
    return obs,coverage

def feature_diagnostics(records,t):
    # Resolve null tombstones BEFORE native feature conversion. These are
    # observed-rank diagnostics only; V2 candidates do not consume features.
    rows=visible(records,t["origin"])
    fs=[FeatureRecord(FeatureRevision(r["series_id"],POWER_PARAMETER,r["event_at"],
                    r["available_at"],r["revision_id"]),r["value"])
        for r in rows if r["value"] is not None]
    sample=Sample(t["target_id"],t["series_id"],t["origin"],t["target_end"],t["target_end"])
    values,used,lineage=build_causal_features(sample,fs,
                    [FeatureSpec("last_daily",POWER_PARAMETER,"lag",1),
                     FeatureSpec("mean_last_7_observed",POWER_PARAMETER,"mean",7)],missing="none")
    return {"values":values,"selected_revision_count":len(used),"lineage_sha256":lineage,
            "catalog_scope":"latest visible known rows, null tombstones resolved first",
            "used_in_v2_model":False}

def _scope(snapshot,span):
    verify_snapshot(snapshot)
    m=snapshot["manifest"]
    if m["source_url"]!=power_source_url(*span) or m["parser"]!="power_daily_json":
        raise ValueError("wrong registered POWER split")

def prepare_power(pre):
    _scope(pre,POWER_PRE)
    pre_targets=week_targets(POWER_PRE[0],date(2023,12,25))
    held=week_targets(POWER_HELD[0],date(2024,12,23))
    obs,coverage=weekly_observations(pre["records"],pre_targets,pre["manifest"]["retrieved_at"])
    c=config(CONFIG);provenance={"source_url":pre["manifest"]["source_url"],"license":POWER_LICENSE,
                                 "timezone":"UTC","availability_basis":POWER_BASIS}
    if len(pre_targets)!=c["train_origins"]+c["development_origins"]:
        raise ValueError("registered fold geometry mismatch")
    issued=[];diagnostics=[];protocol=None
    for t in held:
        ts,revs=dataset(pre_targets+[t],obs)
        pr,issuances=issue_forecasts(ts,revs,c,provenance)
        if len(issuances)!=1 or protocol is not None and protocol!=pr:
            raise ValueError("fixed preheld folds/protocol mismatch")
        protocol=pr;issued+=issuances
        diagnostics.append({"target_id":t["target_id"],**feature_diagnostics(pre["records"],t)})
    body={"version":"APE.RealDataPrepared.v3","evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
          "pre_snapshot_sha256":pre["snapshot_sha256"],"pre_manifest":pre["manifest"],
          "protocol":protocol,"protocol_sha256":fingerprint(protocol),"code_sha256":code_fingerprint(),
          "config":c,"pre_target_count":len(pre_targets),"pre_coverage":coverage,
          "held_targets":held,"issuances":issued,"feature_diagnostics":diagnostics,
          "availability_limitation":POWER_BASIS,
          "fit_policy":"fixed preheld train/development universe; no held label fit; V2 native candidate selected on visible development; no calibration transform or refit"}
    return {**body,"prepared_sha256":fingerprint(body)}

def _checked_prepared(prepared,pre,expected):
    if digest(expected)!=fingerprint({k:v for k,v in prepared.items() if k!="prepared_sha256"}) or prepared.get("prepared_sha256")!=expected:
        raise ValueError("frozen issuance digest mismatch")
    if (prepared.get("version")!="APE.RealDataPrepared.v3" or prepared.get("evidence_lane")!="HISTORICAL_ONLY"
            or prepared.get("formal_gate_advanced") is not False or prepared["code_sha256"]!=code_fingerprint()
            or prepared["pre_snapshot_sha256"]!=pre["snapshot_sha256"] or prepared["pre_manifest"]!=pre["manifest"]
            or prepared["config"]!=CONFIG or prepared["held_targets"]!=week_targets(POWER_HELD[0],date(2024,12,23))
            or prepared["protocol_sha256"]!=fingerprint(prepared["protocol"])):
        raise ValueError("frozen issuance source/scope/code mismatch")
    ids=[i["source"]["target"]["target_id"] for i in prepared["issuances"]]
    if ids!=[t["target_id"] for t in prepared["held_targets"]]:
        raise ValueError("missing or duplicate held issuance")
    for i in prepared["issuances"]:
        if any(w["prediction"]["protocol_sha256"]!=prepared["protocol_sha256"] or
               w["prediction"]["code_sha256"]!=prepared["code_sha256"] for w in i["forecasts"]):
            raise ValueError("issuance protocol/code mismatch")

def reconcile_power(prepared,pre,held,expected):
    _scope(pre,POWER_PRE);_scope(held,POWER_HELD)
    _checked_prepared(prepared,pre,expected)
    pre_targets=week_targets(POWER_PRE[0],date(2023,12,25))
    pre_obs,_=weekly_observations(pre["records"],pre_targets,pre["manifest"]["retrieved_at"])
    held_obs,coverage=weekly_observations(held["records"],prepared["held_targets"],held["manifest"]["retrieved_at"])
    ts,revs=dataset(pre_targets+prepared["held_targets"],pre_obs+held_obs)
    pairs=reconcile_issued(prepared["issuances"],revs,reconciled_at=held["manifest"]["retrieved_at"],
                           declared_candidates=CONFIG["candidates"])
    summary=summarize_pairs(pairs,CONFIG["candidates"])
    matched=[p for p in pairs if p["paired"]]
    by={i["source"]["target"]["target_id"]:i for i in prepared["issuances"]}
    metrics=None;boot=None
    if matched:
        ys=[p["outcome"] for p in matched]
        metrics={}
        for arm,ident in (("baseline","empirical"),("candidate",CANDIDATE)):
            qs=[next(w["prediction"]["distribution"]["values"] for w in by[p["target_id"]]["forecasts"]
                     if w["prediction"]["candidate_id"]==ident) for p in matched]
            q=quantile_forecast_metrics(qs,ys,quantiles=SHAPE["levels"])
            metrics[arm]={"mean_pinball":q["mean_pinball"],
                          "wis":weighted_interval_score(qs,ys,quantiles=SHAPE["levels"]),
                          "outer_interval_coverage":q["outer_interval_coverage"],
                          "outer_interval_mean_width":q["outer_interval_mean_width"]}
        if len(matched)>=8:
            # Ordered weekly pairs; if any gaps, no fixed-calendar block claim.
            origins=[timestamp(p["origin"]) for p in matched]
            if all(b-a==timedelta(days=7) for a,b in zip(origins,origins[1:])):
                boot=paired_block_bootstrap([p["candidate_loss"] for p in matched],
                      [p["baseline_loss"] for p in matched],block_length=4,replicates=2000,seed=20261227)
    disposition="INSUFFICIENT_DATA" if len(matched)<40 else "RETAIN_BASE_STOP"
    if len(matched)>=40 and boot is not None and boot["relative_improvement"] is not None and boot["relative_improvement"]>=.01 and boot["loss_difference_ci95"][1]<0:
        disposition="PROMISING_EXPLORATORY"
    receipt=seal_exploratory_receipt({"kind":"quantile","protocol_sha256":prepared["protocol_sha256"],
              "source_sha256":fingerprint([pre["snapshot_sha256"],held["snapshot_sha256"]]),
              "model_sha256":fingerprint([i["forecasts"][1]["prediction"]["model_sha256"] for i in prepared["issuances"]]),
              "baseline_sha256":fingerprint([i["forecasts"][0]["prediction"]["model_sha256"] for i in prepared["issuances"]]),
              "scores":metrics,"paired_bootstrap_ci":list(boot["loss_difference_ci95"]) if boot else None,
              "paired_count":len(matched),"adverse_count":sum(p["candidate_loss"]>p["baseline_loss"] for p in matched),
              "trial_count":1,"disposition":disposition,"formal_gate_advanced":False})
    verify_exploratory_receipt(receipt)
    body={"version":"APE.RealDataReconciled.v3","evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
          "prepared_sha256":expected,"held_snapshot_sha256":held["snapshot_sha256"],"held_manifest":held["manifest"],
          "target_count":len(prepared["held_targets"]),"eligible_label_count":sum(c["eligible"] for c in coverage),
          "issued_target_count":len(prepared["issuances"]),"scored_pair_count":len(matched),
          "coverage":coverage,"pairs":pairs,"comparison_groups":summary,"metrics":metrics,"bootstrap":boot,
          "research_memory_receipt":receipt,"limitations":POWER_BASIS+"; no prospective calibration, live model or scientific acceptance"}
    return {**body,"reconciliation_sha256":fingerprint(body)}

