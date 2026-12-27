"""Read-only private operational dashboard from pinned local receipts.

Displays allowlisted aggregate fields only. A caller's readback timestamp is
not a source event timestamp, nor evidence of external timestamp authority.
"""
import argparse, hashlib, html, json, math
from pathlib import Path
from collections import Counter
from .core import fingerprint, parse_json, timestamp, canonical_json
from .forecast_contract import digest, verify_prediction
from .algorithm_walk_v3 import VERSION as V3_RUN
from .algorithm_candidates_v3 import CANDIDATES, VERSION as V3_MODEL
from .model_registry import BASELINE
from .routing_profile_v1 import _verify_native_report
from .shadow_prospective_v3 import MODE

KINDS=("benchmark","queue","formula","shadow")
MAX_BYTES=96*1024*1024
QUEUE_STATES=("READY","WAITING","DUPLICATE","REFUSED","STARTED","COMPLETED","UNKNOWN_EFFECT")
FORMULA_GROUPS=("stable","reverse","weak","base","cycle","noise","missing","delay")
FORMULA_ARMS=("base","full","mean","dispersion","worst")
REASON_GROUPS={"UNSUPPORTED_TARGET_KIND":"INCOMPATIBLE",
"REQUIRES_DECLARED_FIXED_TRIAL_COUNT":"INCOMPATIBLE","REQUIRES_COMPLETE_DECLARED_COMPOSITION_SUPPORT":"INCOMPATIBLE",
"REQUIRES_DECLARED_BOUNDED_COUNT_DOMAIN":"INCOMPATIBLE","NO_ADMITTED_TRAIN_LABEL":"MISSING_DATA",
"NO_ADMITTED_DEVELOPMENT_LABEL":"MISSING_DATA","NO_ADMITTED_SEASONAL_PHASE_MATCH":"MISSING_DATA",
"NO_ADMITTED_EXACT_SEASONAL_LAG":"MISSING_DATA","NO_ADMITTED_SEASONAL_RESIDUAL_PAIR":"MISSING_DATA",
"INSUFFICIENT_VARIANCE_SAMPLE":"MISSING_DATA","INSUFFICIENT_DISPERSION_SAMPLE":"MISSING_DATA",
"NO_POSITIVE_TRAIN_LABEL":"MISSING_DATA","NO_POSITIVE_NB_OVERDISPERSION":"INCOMPATIBLE",
"TRAIN_BUDGET_EXCEEDED":"BUDGET","PREDECLARED_FIT_BUDGET_EXHAUSTED":"BUDGET",
"NONFINITE_LOG_MASS":"NUMERICAL","NO_FINITE_MASS":"NUMERICAL","POSITIVE_MASS_UNDERFLOW":"NUMERICAL",
"BETA_CONCENTRATION_UNREPRESENTABLE":"NUMERICAL","GAUSSIAN_SCALE_UNREPRESENTABLE":"NUMERICAL",
"NB_DISPERSION_UNREPRESENTABLE":"NUMERICAL","NATIVE_NUMERICAL_FAILURE":"NUMERICAL",
"NATIVE_LOGISTIC_FIT_OR_PREDICT_FAILED":"FIT_FAILURE","DEVELOPMENT_SCORE_INVALID":"FIT_FAILURE"}
FAILURES=("INCOMPATIBLE","MISSING_DATA","BUDGET","NUMERICAL","FIT_FAILURE","OTHER_RECORDED")

def _utc(v):
    if type(v) is not str or not v.endswith(("Z","+00:00")): raise ValueError("explicit UTC required")
    return timestamp(v)
def _sha(raw):return hashlib.sha256(raw).hexdigest()
def _integer(v):
    if type(v) is not int or v<0: raise ValueError("nonnegative exact counter required")
    return v
def _sealed(v,field):
    digest(v[field])
    if fingerprint({k:x for k,x in v.items() if k!=field})!=v[field]:
        raise ValueError("internal receipt checksum mismatch")
def _num(v):
    if type(v) not in (int,float) or not math.isfinite(v): raise ValueError("finite numeric required")
    return v
def _pinned_json(raw,expected_sha256):
    digest(expected_sha256)
    if type(raw) is not bytes or len(raw)>MAX_BYTES or _sha(raw)!=expected_sha256:
        raise ValueError("receipt bytes do not match expected pin")
    return parse_json(raw.decode("utf-8"))
def _benchmark_metadata(v):
    _sealed(v,"run_sha256")
    if v["version"]!=V3_RUN or v["evidence_lane"]!="HISTORICAL_ONLY" or v["formal_gate_advanced"] is not False:
        raise ValueError("historical V3 run required")
    return {"receipt_sha256":v["run_sha256"],"historical_reconciled_at":_utc(v["reconciled_at"]).isoformat(),
            "scope":"Pinned report metadata only; catalog unavailable, no numeric verification"}
def summarize_benchmark(report_raw,*,expected_report_sha256,payload_raw,expected_payload_sha256,
                        source_raw,expected_source_sha256):
    """Shared B/F verifier reconciles the pinned full native run/catalog; no refit."""
    v=_pinned_json(report_raw,expected_report_sha256)
    payload=_pinned_json(payload_raw,expected_payload_sha256)
    record=_pinned_json(source_raw,expected_source_sha256)
    _benchmark_metadata(v)
    protocol,issuances,paired=_verify_native_report(v,payload,record)
    roster=protocol["config"]["candidates"]
    models={x:Counter() for x in roster}
    for i in issuances.values():
        for w in i["forecasts"]:
            p=w["prediction"];name=p["candidate_id"]
            if name==BASELINE:continue
            c=models[name];c["issued"]+=1;c[p["state"]]+=1
            c["fit_attempts"]+=_integer(w["attempted_fit_count"])
            if p["state"]=="PREDICT":c["native_v3" if p["model_version"]==V3_MODEL else "legacy_fit"]+=1
            else:c[REASON_GROUPS.get(p["reason"],"OTHER_RECORDED")]+=1
    for pair in v["paired_rows"]:
        c=models[pair["candidate_id"]];c[pair["outcome_status"]]+=1
        if pair["paired"]:
            c["paired"]+=1
            if pair["candidate_loss"]>pair["baseline_loss"]:c["adverse"]+=1
    n=len(issuances)
    return {"receipt_sha256":v["run_sha256"],"historical_reconciled_at":_utc(v["reconciled_at"]).isoformat(),
            "target_count":v["target_count"],"issued_targets":n,"candidate_rows":len(v["paired_rows"]),
            "total_forecasts_including_baseline":n+len(v["paired_rows"]),
            "catalog_sha256":expected_payload_sha256,"source_record_bytes_sha256":expected_source_sha256,
            "models":[{"model":x,**{k:models[x][k] for k in ("issued","PREDICT","BASELINE","ABSTAIN","native_v3","legacy_fit","fit_attempts","RESOLVED","UNKNOWN","paired","adverse",*FAILURES)}} for x in roster]}

def summarize_queue(v):
    _sealed(v,"checkpoint_sha256")
    version=v["version"]
    if version not in ("APE.ResearchLoop.v3","APE.ResearchSupervisor.v1") or v["external_effects_authorized"] is not False:
        raise ValueError("offline checkpoint required")
    rows=v["items"];ids=set();counts=Counter()
    common={"receipt_sha256":v["checkpoint_sha256"],"items":len(rows),"events":_integer(v["event_count"])}
    if version=="APE.ResearchLoop.v3":
        if v["formal_gates_advanced"] is not False:raise ValueError("unexpected gate")
        for row in rows:
            ident=digest(row["hypothesis_id"])
            if ident in ids or row["status"] not in QUEUE_STATES:raise ValueError("invalid queue row")
            ids.add(ident);counts[row["status"]]+=1;_integer(row["spent_units"])
        spent=_integer(v["spent_units"])
        if spent!=sum(r["spent_units"] for r in rows):raise ValueError("queue spent mismatch")
        # Lease status is not exposed by the older fixture; do not invent it.
        units={"fixture_units":{"spent":spent,"remaining":_integer(v["remaining_units"])}}
        scope="Previous offline synthetic fixture checkpoint; not current live queue"
    else:
        if v["formal_gate_advanced"] is not False:raise ValueError("unexpected gate")
        charge=dict.fromkeys(("jobs","fits","seconds"),0);actual_completed_fits=0
        for row in rows:
            ident=digest(row["job_id"])
            if ident in ids or row["status"] not in ("READY","STARTED","COMPLETED","UNKNOWN_EFFECT"):raise ValueError("invalid supervisor row")
            ids.add(ident);counts[row["status"]]+=1
            if fingerprint({k:x for k,x in row.items() if k not in ("job_id","status","receipt_id","attempted_fits")})!=ident:raise ValueError("job hash mismatch")
            if row["status"]!="READY":
                charge["jobs"]+=1;charge["fits"]+=_integer(row["fit_units"]);charge["seconds"]+=_integer(row["seconds"])
            if row["status"]=="COMPLETED":
                digest(row["receipt_id"]);actual=_integer(row["attempted_fits"])
                if actual>row["fit_units"]:raise ValueError("actual fits exceed reservation")
                actual_completed_fits+=actual
            elif row["receipt_id"] is not None or row["attempted_fits"] is not None:raise ValueError("receipt on unresolved job")
        if charge!=v["spent"] or any(_integer(v["remaining"][k])+charge[k]!=_integer(v["budget"][k]) for k in charge):raise ValueError("supervisor budget mismatch")
        units={k:{"reserved":charge[k],"remaining":v["remaining"][k]} for k in charge}
        common.update({"actual_completed_fits":actual_completed_fits,
                       "actual_fits_status":"PARTIAL_UNKNOWN_EFFECT_OR_ACTIVE" if counts["STARTED"] or counts["UNKNOWN_EFFECT"] else "COMPLETE_CHECKPOINT",
                       "elapsed_handler_time":"UNKNOWN_NOT_IN_CHECKPOINT"})
        scope="Actual bounded offline supervisor checkpoint; units are reserved budget, not measured usage; no scheduler or external work"
    return {**common,"states":{k:counts[k] for k in QUEUE_STATES},"units":units,"scope":scope}
def summarize_formula(v):
    """P160-163 registered synthetic stress aggregate only, raw SHA pinned by caller."""
    if type(v) is not dict or set(v)!=set(FORMULA_GROUPS):raise ValueError("unknown stress receipt")
    out=[]
    for k in FORMULA_GROUPS:
        if set(v[k])!=set(FORMULA_ARMS):raise ValueError("incomplete formula comparison")
        for a in FORMULA_ARMS:
            row=v[k][a]
            if set(row)!={"brier","delta_vs_full","adverse","CI"}:raise ValueError("formula metric mismatch")
            if not 0<=_num(row["brier"])<=1 or len(row["CI"])!=2 or _num(row["CI"][0])>_num(row["CI"][1]):raise ValueError("invalid stress comparison")
            _integer(row["adverse"]);_num(row["delta_vs_full"])
        out.append({"regime":k,"base_brier":v[k]["base"]["brier"],"full_brier":v[k]["full"]["brier"],
                    "base_minus_full":v[k]["base"]["delta_vs_full"],"full_worse":v[k]["full"]["brier"]>v[k]["base"]["brier"]})
    return {"scope":"P160-163 exploratory synthetic stress; not model acceptance",
            "regime_count":len(out),"arms_per_regime":len(FORMULA_ARMS),"regimes":out}
def summarize_shadow(v):
    _sealed(v,"comparison_sha256")
    if v["mode"]!=MODE or v["disposition"]!="OFFLINE_FIXTURE_ONLY_NO_PROMOTION":raise ValueError("offline shadow only")
    rows=[]
    for k in ("v2","v3"):
        r=v[k];_sealed(r,"assessment_sha256")
        if r["mode"]!=MODE or r["state"] not in ("NOT_DUE","RECONCILED_FIXTURE"):raise ValueError("wrong shadow assessment")
        rows.append({"arm":k.upper(),"as_of":_utc(r["as_of"]).isoformat(),"state":r["state"],
                     "resolved":_integer(r["resolved_count"]),"unknown":_integer(r["unknown_count"]),
                     "receipt_sha256":r["assessment_sha256"]})
    if [(r["resolved"],r["unknown"],r["as_of"],r["state"]) for r in rows][0]!=[(r["resolved"],r["unknown"],r["as_of"],r["state"]) for r in rows][1]:
        raise ValueError("shadow cohort mismatch")
    return {"receipt_sha256":v["comparison_sha256"],"arms":rows,
            "scope":"Synthetic shadow only; no live forecast history"}
SUMMARIZERS={"queue":summarize_queue,"formula":summarize_formula,"shadow":summarize_shadow}
def read_dashboard(entries,*,as_of,stale_hours=24):
    """Read caller-pinned regular local files; never include their paths or raw payloads."""
    now=_utc(as_of)
    if type(stale_hours) is not int or not 1<=stale_hours<=8760:raise ValueError("invalid freshness window")
    if type(entries) is not dict or not set(entries)<=set(KINDS):raise ValueError("unknown receipt section")
    sections={}
    for k in KINDS:
        if k not in entries:sections[k]={"state":"UNKNOWN","reason":"No pinned receipt supplied"};continue
        e=entries[k]
        basefields={"path","sha256","observed_at"}
        if type(e) is not dict or (set(e)!=basefields and not (k=="benchmark" and set(e)==basefields|{"catalog","source_record"})):
            raise ValueError("invalid receipt descriptor")
        pin=digest(e["sha256"]);when=_utc(e["observed_at"]);age=(now-when).total_seconds()
        if age<0:raise ValueError("future readback time")
        def read(d):
            path=Path(d["path"])
            if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_BYTES:raise ValueError("bounded regular receipt required")
            raw=path.read_bytes();_pinned_json(raw,d["sha256"]);return raw
        raw=read(e);stale=age>stale_hours*3600
        if k=="benchmark":
            if "catalog" in e:
                for d in (e["catalog"],e["source_record"]):
                    if type(d) is not dict or set(d)!={"path","sha256"}:raise ValueError("catalog pins required")
                section=summarize_benchmark(raw,expected_report_sha256=pin,payload_raw=read(e["catalog"]),
                  expected_payload_sha256=e["catalog"]["sha256"],source_raw=read(e["source_record"]),
                  expected_source_sha256=e["source_record"]["sha256"])
                state="STALE_READBACK" if stale else "VERIFIED_READBACK"
            else:
                section=_benchmark_metadata(_pinned_json(raw,pin));state="STALE_METADATA_ONLY" if stale else "METADATA_ONLY"
        else:
            section=SUMMARIZERS[k](_pinned_json(raw,pin));state="STALE_READBACK" if stale else "VERIFIED_READBACK"
        sections[k]={"state":state,"observed_at":when.isoformat(),"receipt_bytes_sha256":pin, "summary":section}
    body={"version":"APE.OperationalDashboard.v3","as_of":now.isoformat(),"stale_hours":stale_hours,
          "sections":sections,"formal_gate_advanced":False,"live_forecast_history":"UNKNOWN_NOT_ACCESSED"}
    return {**body,"dashboard_sha256":fingerprint(body)}
def _verify_public_projection(report):
    """Deny additional/unknown text even in a re-sealed render input."""
    if set(report)!={"version","as_of","stale_hours","sections","formal_gate_advanced","live_forecast_history","dashboard_sha256"} or report["version"]!="APE.OperationalDashboard.v3" or report["formal_gate_advanced"] is not False or report["live_forecast_history"]!="UNKNOWN_NOT_ACCESSED" or set(report["sections"])!=set(KINDS):
        raise ValueError("invalid render projection")
    _utc(report["as_of"]);_integer(report["stale_hours"])
    keys={
        "benchmark":{"receipt_sha256","historical_reconciled_at","target_count","issued_targets","candidate_rows","total_forecasts_including_baseline","catalog_sha256","source_record_bytes_sha256","models"},
        "queue":{"receipt_sha256","items","states","units","scope","events"},
        "formula":{"scope","regime_count","arms_per_regime","regimes"},
        "shadow":{"receipt_sha256","arms","scope"}}
    rowkeys={"models":{"model","issued","PREDICT","BASELINE","ABSTAIN","native_v3","legacy_fit","fit_attempts","RESOLVED","UNKNOWN","paired","adverse",*FAILURES},
             "regimes":{"regime","base_brier","full_brier","base_minus_full","full_worse"},
             "arms":{"arm","as_of","state","resolved","unknown","receipt_sha256"}}
    def atom(key,value):
        if key in ("receipt_sha256","receipt_bytes_sha256","catalog_sha256","source_record_bytes_sha256"):digest(value)
        elif key in ("observed_at","as_of","historical_reconciled_at"):_utc(value)
        elif key=="model":
            if value not in CANDIDATES:raise ValueError("unknown model display")
        elif key=="regime":
            if value not in FORMULA_GROUPS:raise ValueError("unknown regime display")
        elif key=="arm":
            if value not in ("V2","V3"):raise ValueError("unknown shadow arm")
        elif key=="state":
            if value not in ("NOT_DUE","RECONCILED_FIXTURE"):raise ValueError("unknown shadow state")
        elif key=="scope":
            if value not in ("P160-163 exploratory synthetic stress; not model acceptance","Synthetic shadow only; no live forecast history","Previous offline synthetic fixture checkpoint; not current live queue","Actual bounded offline supervisor checkpoint; units are reserved budget, not measured usage; no scheduler or external work","Pinned report metadata only; catalog unavailable, no numeric verification"):raise ValueError("unknown display scope")
        elif key=="actual_fits_status":
            if value not in ("PARTIAL_UNKNOWN_EFFECT_OR_ACTIVE","COMPLETE_CHECKPOINT"):raise ValueError("unknown fit usage status")
        elif key=="elapsed_handler_time":
            if value!="UNKNOWN_NOT_IN_CHECKPOINT":raise ValueError("unsupported elapsed time claim")
        elif key=="full_worse":
            if type(value) is not bool:raise ValueError("boolean required")
        elif key in ("base_brier","full_brier","base_minus_full"):_num(value)
        else:_integer(value)
    for k,s in report["sections"].items():
        if s.get("state")=="UNKNOWN":
            if s!={"state":"UNKNOWN","reason":"No pinned receipt supplied"}:raise ValueError("invalid unknown display")
            continue
        if set(s)!={"state","observed_at","receipt_bytes_sha256","summary"} or s["state"] not in ("STALE_READBACK","VERIFIED_READBACK","METADATA_ONLY","STALE_METADATA_ONLY"):raise ValueError("unknown section display")
        metadata=s["state"] in ("METADATA_ONLY","STALE_METADATA_ONLY")
        if metadata and k!="benchmark":raise ValueError("metadata state only for benchmark")
        expected_keys={"receipt_sha256","historical_reconciled_at","scope"} if metadata else keys[k]
        if k=="queue" and set(s["summary"].get("units",{}))=={"jobs","fits","seconds"}:
            expected_keys=expected_keys|{"actual_completed_fits","actual_fits_status","elapsed_handler_time"}
        if set(s["summary"])!=expected_keys:raise ValueError("invalid section columns")
        age=(_utc(report["as_of"])-_utc(s["observed_at"])).total_seconds()
        if age<0 or (age>report["stale_hours"]*3600)!=(s["state"].startswith("STALE")):raise ValueError("incorrect rendered freshness")
        if k=="benchmark" and not metadata:
            z=s["summary"];n=_integer(z["issued_targets"]);total=_integer(z["target_count"])
            if n>total or z["candidate_rows"]!=n*len(z["models"]) or z["total_forecasts_including_baseline"]!=n+z["candidate_rows"] or len({r["model"] for r in z["models"]})!=len(z["models"]):raise ValueError("invalid benchmark denominators")
            for r in z["models"]:
                if (r["issued"]!=n or r["PREDICT"]+r["BASELINE"]+r["ABSTAIN"]!=n or r["RESOLVED"]+r["UNKNOWN"]!=n or r["native_v3"]+r["legacy_fit"]!=r["PREDICT"] or sum(r[x] for x in FAILURES)!=r["BASELINE"]+r["ABSTAIN"] or not 0<=r["adverse"]<=r["paired"]<=r["RESOLVED"]<=n):raise ValueError("impossible model counters")
        if k=="queue":
            z=s["summary"]
            if sum(z["states"].values())!=z["items"]:raise ValueError("invalid queue denominators")
            if "actual_completed_fits" in z:
                u=z["units"];counts=z["states"]
                if (u["jobs"]["reserved"]!=counts["COMPLETED"]+counts["STARTED"]+counts["UNKNOWN_EFFECT"] or not 0<=z["actual_completed_fits"]<=u["fits"]["reserved"] or (z["actual_fits_status"]=="PARTIAL_UNKNOWN_EFFECT_OR_ACTIVE")!=bool(counts["STARTED"] or counts["UNKNOWN_EFFECT"])):raise ValueError("invalid actual/reserved usage")
        atom("observed_at",s["observed_at"]);atom("receipt_bytes_sha256",s["receipt_bytes_sha256"])
        for x,val in s["summary"].items():
            if x in rowkeys:
                if type(val) is not list:raise ValueError("invalid display rows")
                for row in val:
                    if set(row)!=rowkeys[x]:raise ValueError("unknown display column")
                    for field,value in row.items():atom(field,value)
            elif x=="units":
                if set(val) not in ({"fixture_units"},{"jobs","fits","seconds"}):raise ValueError("invalid units")
                for unit in val.values():
                    expected="spent" if set(val)=={"fixture_units"} else "reserved"
                    if set(unit)!={expected,"remaining"}:raise ValueError("invalid unit counters")
                    _integer(unit[expected]);_integer(unit["remaining"])
            elif x=="states":
                if set(val)!=set(QUEUE_STATES):raise ValueError("invalid queue states")
                for value in val.values():_integer(value)
            else:atom(x,val)

def render_html(report,*,expected_sha256):
    digest(expected_sha256)
    _sealed(report,"dashboard_sha256")
    if report["dashboard_sha256"]!=expected_sha256:raise ValueError("derived dashboard pin mismatch")
    _verify_public_projection(report)
    # Only objects returned by read_dashboard should be rendered; HTML escaping
    # protects text but is not a substitute for allowlisted projection.
    if report.get("version")!="APE.OperationalDashboard.v3":raise ValueError("wrong dashboard")
    def safe(v):return html.escape(str(v))
    parts=["<!doctype html><meta charset=utf-8><title>APE local research dashboard</title>",
           "<style>body{font:15px system-ui;background:#102030;color:#edf4f9;margin:24px}section{background:#173349;padding:18px;margin:14px 0;border-radius:10px}h2{color:#7fd6c8}table{border-collapse:collapse; width:100%}td,th{padding:6px;border-bottom:1px solid #36536a;text-align:left}small{word-break:break-all;color:#b9ced9}pre{white-space:pre-wrap} .warn{color:#ffc980}</style>",
           "<h1>APE | offline research dashboard</h1><p>Readback as-of "+safe(report["as_of"])+"; historical/synthetic only. No live forecast history accessed. No gate advanced.</p>"]
    for k in KINDS:
        s=report["sections"][k];parts.append("<section><h2>"+safe(k.title())+" | "+safe(s["state"])+"</h2>")
        if s["state"]=="UNKNOWN":parts.append("<p class=warn>No pinned receipt supplied.</p>")
        else:
            parts.append("<small>Read "+safe(s["observed_at"])+" | SHA256 "+safe(s["receipt_bytes_sha256"])+"</small>")
            summary=s["summary"]
            for key,val in summary.items():
                if isinstance(val,list) and val and isinstance(val[0],dict):
                    groups=[list(val[0])]
                    if key=="models":
                        groups=[[h for h in val[0] if h not in FAILURES],["model",*FAILURES]]
                    for heads in groups:
                        if key=="models" and heads[1] in FAILURES:parts.append("<p>Fallback and abstention reason groups (counts, no pooled loss)</p>")
                        parts.append("<table><tr>"+"".join("<th>"+safe(h)+"</th>" for h in heads)+"</tr>")
                        for row in val:parts.append("<tr>"+"".join("<td>"+safe(row[h])+"</td>" for h in heads)+"</tr>")
                        parts.append("</table>")
                else:parts.append("<p>"+safe(key)+": "+safe(val)+"</p>")
        parts.append("</section>")
    return "".join(parts)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("spec");p.add_argument("--as-of",required=True);p.add_argument("--output",required=True);p.add_argument("--stale-hours",type=int,default=24)
    a=p.parse_args();report=read_dashboard(json.loads(Path(a.spec).read_text(encoding="utf-8")),as_of=a.as_of,stale_hours=a.stale_hours)
    # Dedicated explicit artifact: never overwrite an existing output.
    with Path(a.output).open("x",encoding="utf-8") as f:f.write(render_html(report,expected_sha256=report["dashboard_sha256"]))
    print(canonical_json(report))
if __name__=="__main__":main()

# P206-209: extension of the existing projection, not a new ledger or renderer.
V2_SCOPE = "Exact-code offline supervisor ledger; measured completed handler time only; no live history"
def _snapshot_bytes(path):
    path=Path(path).absolute()
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular pinned quiescent snapshot required")
    if any(Path(str(path)+s).exists() for s in ("-wal","-shm","-journal")):
        raise ValueError("unquiescent SQLite snapshot")
    if not 0<path.stat().st_size<=MAX_BYTES:
        raise ValueError("bounded snapshot required")
    with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("snapshot too large")
    return path,_sha(raw)

def _ledger_benchmark(v):
    counts=Counter();models={}
    for i in v["issuances"]:
        for w in i["forecasts"]:
            p=w["prediction"]; name=p["candidate_id"];c=models.setdefault(name,Counter())
            if name not in CANDIDATES and name!=BASELINE:raise ValueError("unexpected model")
            c["issued"]+=1;c[p["state"]]+=1
            c["actual_fits"]+=_integer(w["attempted_fit_count"])
            if p["state"]!="PREDICT":c[REASON_GROUPS.get(p["reason"],"OTHER_RECORDED")]+=1
            counts["forecasts"]+=1;counts["fits"]+=w["attempted_fit_count"]
    for row in v["paired_rows"]:
        m=models[row["candidate_id"]];m[row["outcome_status"]]+=1
        if row["paired"]:
            m["paired"]+=1;m["adverse"]+=int(row["candidate_loss"]>row["baseline_loss"])
    return {"run_sha256":digest(v["run_sha256"]),"requested_targets":_integer(v["target_count"]),
            "issued_targets":len(v["issuances"]),"total_forecasts":counts["forecasts"],
            "paired_rows":len(v["paired_rows"]),"actual_fits":counts["fits"],
            "baseline_issued_counts":{k:models.get(BASELINE,Counter())[k] for k in ("issued","PREDICT","BASELINE","ABSTAIN","actual_fits")},
            "models":[{"model":name,**{k:models[name][k] for k in
              ("issued","PREDICT","BASELINE","ABSTAIN","actual_fits","RESOLVED","UNKNOWN","paired","adverse",*FAILURES)}}
              for name in sorted(models) if name!=BASELINE]}

def _source_projection(source):
    # The v2 verifier validates the registry binding; never expose raw paths,
    # unbounded provider strings, credentials, observations or source labels.
    return {"raw_sha256":digest(source["raw_sha256"]),"raw_bytes":_integer(source["raw_size"]),
            "payload_sha256":digest(source["payload_sha256"]),
            "registry_record_sha256":fingerprint(source["registry_record"])}

def read_supervisor_v2_projection(entry,*,as_of,stale_hours=24):
    """Read only a caller-pinned quiescent snapshot using the exact v2 runtime.
    An older code-fingerprint mismatch is rejected; use its retained runtime.
    No live database, worker registration, fits or mutation performed.
    """
    import sqlite3
    from contextlib import closing
    from . import research_supervisor_v2 as supervisor
    from .core import code_fingerprint
    if type(entry) is not dict or set(entry)!={"path","sha256","checkpoint_sha256","code_sha256","observed_at"}:
        raise ValueError("exact snapshot/code/checkpoint pins required")
    for k in ("sha256","checkpoint_sha256","code_sha256"):digest(entry[k])
    if type(stale_hours) is not int or not 1<=stale_hours<=8760:raise ValueError("invalid freshness window")
    now,when=_utc(as_of),_utc(entry["observed_at"]);age=(now-when).total_seconds()
    if age<0:raise ValueError("future readback")
    if code_fingerprint()!=entry["code_sha256"]:raise ValueError("exact retained runtime required")
    path,raw_sha=_snapshot_bytes(entry["path"])
    if raw_sha!=entry["sha256"]:raise ValueError("snapshot SHA differs")
    # Immutable URI is only used on a quiescent, caller-pinned snapshot.
    # It avoids writing WAL-shm metadata; both pre/post byte hashes checked.
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        if conn.execute("PRAGMA query_only").fetchone()!=(1,):raise ValueError("query-only unavailable")
        conn.execute("BEGIN")
        plan,state=supervisor._state(conn)
        cp=supervisor._checkpoint(plan,state)
        if cp["checkpoint_sha256"]!=entry["checkpoint_sha256"] or plan["code_sha256"]!=entry["code_sha256"]:
            raise ValueError("checkpoint or source-code mismatch")
        receipts=state["receipts"]
        controls=Counter()
        for (raw,) in conn.execute("SELECT payload FROM loop_events ORDER BY seq"):
            kind=parse_json(raw)["kind"];controls[kind]+=1
        if sum(controls.values())!=cp["event_count"]:raise ValueError("control/event mismatch")
        jobs=[];measured_cpu=0;runs={}
        for kind in supervisor.JOBS:
            row=receipts.get(kind)
            active=cp["active_job"] and cp["active_job"]["job"]["kind"]==kind
            if row is None:
                phase=("RUNNING" if active else "READY" if cp["next_job"]==kind else
                       "WAIT_DATA" if cp["status"]=="WAIT_DATA" and kind=="G3_BENCHMARK" else "NOT_FINISHED")
                j=cp["active_job"]["job"] if active else None
                jobs.append({"kind":kind,"state":phase,"job_id":digest(j["job_id"]) if j else "UNKNOWN",
                             "generation":_integer(j["generation"]) if j else None,
                             "parents":[digest(d) for d in j["parents"]] if j else [],
                             "reserved_fits":_integer(j["fits"]) if j else None,"reserved_seconds":_integer(j["seconds"]) if j else None,
                             "elapsed_ms":None,"cpu_ms":None,"receipt_id":"UNKNOWN"})
                continue
            j=row["job"]
            if row["receipt_id"]!=cp["receipts"][kind]:raise ValueError("receipt pin mismatch")
            cpu=_integer(row["cpu_ms"]);measured_cpu+=cpu
            jobs.append({"kind":kind,"state":"COMPLETE","job_id":digest(j["job_id"]),
                            "generation":_integer(j["generation"]),"parents":[digest(d) for d in j["parents"]],
                            "reserved_fits":_integer(j["fits"]),"reserved_seconds":_integer(j["seconds"]),
                            "elapsed_ms":_integer(row["elapsed_ms"]),"cpu_ms":cpu,"receipt_id":digest(row["receipt_id"])})
            if kind in ("G1_BENCHMARK","G3_BENCHMARK"):
                runs[kind]=_ledger_benchmark(row["result"])
        reserved={k:_integer(cp["reserved_"+k]) for k in ("jobs","fits","seconds")}
        elapsed=sum(r["elapsed_ms"] or 0 for r in jobs);fits=sum(r["actual_fits"] for r in runs.values())
        if (elapsed!=cp["elapsed_ms_completed"] or fits!=cp["actual_fits_completed"]
                or len(receipts)>reserved["jobs"] or fits>reserved["fits"]):
            raise ValueError("completed telemetry mismatch")
        # Derived from exact verifier, not a second queue. G2 is development
        # only, MEMORY separately preserves the B outcome.
        hyp=cp["hypothesis"];rank=None
        if hyp:
            rows=[]
            for r in hyp["stats"]:
                if r["candidate"] not in CANDIDATES:raise ValueError("unknown candidate")
                rows.append({"candidate":r["candidate"],"paired_actual":_integer(r["paired_actual"]),
                   "relative_improvement":None if r["relative_improvement"] is None else _num(r["relative_improvement"]),
                   "complete_common":bool(r["complete_common"]),"adverse":_integer(r["adverse"]),
                   "fallback_or_missing":_integer(r["fallback_or_missing"])})
            rank={"development_only":True,"candidate":hyp["candidate"] or "NONE",
                  "parent_run":digest(hyp["parent_run"]),"stats":rows}
        memory=receipts.get("MEMORY")
        decision=None if not memory else {"receipt_id":digest(memory["receipt_id"]),
            "decision":memory["result"]["decision"],"paired_actual":_integer(memory["result"]["paired_actual"]),
            "requested_pairs":_integer(memory["result"]["requested_pairs"]),
            "relative_gain":None if memory["result"]["relative_gain"] is None else _num(memory["result"]["relative_gain"]),
            "adverse":_integer(memory["result"]["adverse"])}
        sources={"A":_source_projection(plan["source"]),"B":"UNKNOWN_NOT_ATTACHED" if not state["transfer"] else _source_projection(state["transfer"]["source"])}
        summary={"scope":V2_SCOPE,"version":supervisor.VERSION,"batch_sha256":digest(cp["batch_sha256"]),
          "checkpoint_sha256":digest(cp["checkpoint_sha256"]),"status":cp["status"],"event_count":_integer(cp["event_count"]),
          "jobs":jobs,"active_slots":int(bool(cp["active_job"])),"next_job":cp["next_job"] or "UNKNOWN",
          "runs":runs,"development_rank":rank,"decision":decision,"sources":sources,
          "budget":{k:_integer(plan["budget"][k]) for k in ("jobs","fits","seconds")},"reserved":reserved,
          "actual_completed_fits":fits,"elapsed_handler_ms_completed":elapsed,"cpu_ms_completed":measured_cpu,
          "actual_usage_scope":"COMPLETED_HANDLERS_ONLY",
          "unresolved_usage":"UNKNOWN_ACTIVE_OR_INTERRUPTED" if cp["status"] in ("RUNNING","UNKNOWN") else "NO_ACTIVE_OR_UNKNOWN_TERMINAL",
          "control_counts":{k:controls[k] for k in ("START","FINISH","ATTACH","PAUSE","RESUME","UNKNOWN","EXHAUSTED")},
          "worker_pool_size":"UNKNOWN_NOT_MEASURED","wait_ms":"UNKNOWN_NOT_MEASURED",
          "peak_ram_bytes":"UNKNOWN_NOT_MEASURED","retry_count":"UNKNOWN_NOT_MEASURED",
          "duplicates_avoided":"UNKNOWN_NOT_MEASURED","live_forecasts":"UNKNOWN_NOT_ACCESSED"}
    if _snapshot_bytes(path)[1]!=raw_sha:raise ValueError("snapshot changed during read")
    return {"state":"STALE_READBACK" if age>stale_hours*3600 else "VERIFIED_READBACK",
            "observed_at":when.isoformat(),"snapshot_sha256":raw_sha,"code_sha256":entry["code_sha256"],"summary":summary}

def read_dashboard_v2(entries,supervisor_entry,*,as_of,stale_hours=24):
    base=read_dashboard(entries,as_of=as_of,stale_hours=stale_hours)
    section=({"state":"UNKNOWN","reason":"No pinned V2 snapshot supplied"} if supervisor_entry is None
          else read_supervisor_v2_projection(supervisor_entry,as_of=as_of,stale_hours=stale_hours))
    body={"version":"APE.OperationalDashboard.v3.SupervisorV2","base":base,"supervisor_v2":section,
          "formal_gate_advanced":False,"live_forecast_history":"UNKNOWN_NOT_ACCESSED"}
    return {**body,"dashboard_sha256":fingerprint(body)}

def render_dashboard_v2(entries,supervisor_entry,*,as_of,expected_sha256,stale_hours=24):
    """Recompute the source projection and compare its external pin.
    Never render arbitrary resealed caller JSON as a verified V2 report.
    """
    digest(expected_sha256)
    report=read_dashboard_v2(entries,supervisor_entry,as_of=as_of,stale_hours=stale_hours)
    if report["dashboard_sha256"]!=expected_sha256:raise ValueError("derived V2 dashboard differs")
    base=report["base"]
    text=render_html(base,expected_sha256=base["dashboard_sha256"])
    section=report["supervisor_v2"]
    def safe(v):return html.escape(str(v))
    # Summary uses only the verified projection. The old dashboard renderer
    # is left unchanged; these cards are presentation of its V2 extension.
    def card(label,value,note):
        return ("<article class=ape-metric><div class=ape-label>"+safe(label)+"</div>"
                "<strong>"+safe(value)+"</strong><p>"+safe(note)+"</p></article>")
    summary=["<style>.ape-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}"
             ".ape-metric{padding:15px;background:#102a3d;border:1px solid #36536a;border-radius:10px}"
             ".ape-metric strong{font-size:28px;color:#b4f4da;display:block;margin:9px 0}"
             ".ape-label{font-weight:600;color:#b9ced9}.ape-metric p{margin:0;color:#edf4f9}"
             "@media(max-width:700px){.ape-cards{grid-template-columns:1fr}}</style>"
             "<section id=supervisor-overview><h2>Tiến độ nghiên cứu | Supervisor V2</h2>"]
    if section["state"]=="UNKNOWN":
        summary.append("<p class=warn>Chưa có snapshot V2 được xác minh; các chỉ số chưa biết.</p>")
    else:
        q=section["summary"];status_labels={"WAIT_DATA":"Chờ dữ liệu","COMPLETE":"Hoàn thành",
                "READY":"Sẵn sàng","RUNNING":"Đang thực hiện","PARTIAL":"Tạm dừng",
                "UNKNOWN":"Chưa rõ tác động","EXHAUSTED":"Hết ngân sách","REJECTED":"Không được chọn"}
        completed=sum(x["state"]=="COMPLETE" for x in q["jobs"])
        b_attached=q["sources"]["B"]!="UNKNOWN_NOT_ATTACHED"
        summary.append("<p class=warn>"+safe(status_labels.get(q["status"],q["status"]))+" ("+safe(q["status"])+")"
            " | "+("Nguồn B đã gắn ledger." if b_attached else "Nguồn B chưa gắn ledger; không có kết quả tích hợp G3.")+"</p>")
        if section["state"]=="STALE_READBACK":summary.append("<p class=warn>Snapshot đã cũ; đây là dữ liệu lưu, không phải trạng thái hiện tại.</p>")
        summary.append("<div class=ape-cards>"+card("Job hoàn thành",f'{completed}/{q["budget"]["jobs"]}',"Số job hoàn thành / tổng ngân sách job")
            +card("Lượt fit đã thực hiện",f'{q["actual_completed_fits"]}/{q["reserved"]["fits"]}',"Thực tế / số đã dự trù cho job bắt đầu")
            +card("Thời gian handler",f'{q["elapsed_handler_ms_completed"]/1000:.3f} giây',f'{q["reserved"]["seconds"]} giây giữ chỗ; không phải tổng thời gian lô')
            +card("Vị trí thực thi đang hoạt động",q["active_slots"],"Quan sát ledger; không suy số worker ngoài ledger")+"</div>")
        if q["unresolved_usage"]=="UNKNOWN_ACTIVE_OR_INTERRUPTED":
            summary.append("<p class=warn>Chưa rõ tài nguyên của job đang chạy hoặc bị gián đoạn; fit/giờ phía trên chỉ tính handler hoàn thành.</p>")
        summary.append("<p>Đây là ảnh chụp nghiên cứu ngoại tuyến đã xác minh. Bảng kỹ thuật và nguồn gốc bằng chứng nằm bên dưới.</p>")
    summary.append("</section>")
    text=text.replace("<section><h2>","".join(summary)+"<section><h2>",1)

    o=["<style>section,td,th{overflow-wrap:anywhere}table{table-layout:auto;max-width:100%}</style><section><h2>Supervisor V2 | "+safe(section["state"])+"</h2>"]
    if section["state"]=="UNKNOWN":
        o.append("<p class=warn>No pinned V2 snapshot supplied.</p>")
    else:
        o.append("<small>Snapshot "+safe(section["snapshot_sha256"])+" | exact code "+safe(section["code_sha256"])+" | read "+safe(section["observed_at"])+"</small>")
        s=section["summary"]
        for key in ("scope","status","batch_sha256","checkpoint_sha256","event_count","active_slots","next_job",
              "budget","reserved","actual_completed_fits","elapsed_handler_ms_completed","cpu_ms_completed",
              "actual_usage_scope","unresolved_usage","control_counts","worker_pool_size","wait_ms","peak_ram_bytes",
              "retry_count","duplicates_avoided","live_forecasts","sources","decision"):
            o.append("<p>"+safe(key)+": "+safe(s[key])+"</p>")
        def table(rows):
            if not rows:return "<p>UNKNOWN / no completed receipts</p>"
            columns=list(rows[0])
            return "<table><tr>"+"".join("<th>"+safe(k)+"</th>" for k in columns)+"</tr>"+"".join(
                "<tr>"+"".join("<td>"+safe(r[k])+"</td>" for k in columns)+"</tr>" for r in rows)+"</table>"
        o.append("<h3>Task tree — completed handler measurements</h3>"+table([{k:r[k] for k in ("kind","state","generation","reserved_fits","reserved_seconds","elapsed_ms","cpu_ms")} for r in s["jobs"]]))
        o.append("<h3>Task and parent receipt links</h3>"+table([{k:r[k] for k in ("kind","job_id","parents","receipt_id")} for r in s["jobs"]]))
        for kind,run in s["runs"].items():
            o.append("<h3>"+safe(kind)+"</h3>")
            for k,v in run.items():
                if k!="models":o.append("<p>"+safe(k)+": "+safe(v)+"</p>")
            o.append(table([{k:r[k] for k in r if k not in FAILURES} for r in run["models"]]))
            o.append(table([{k:r[k] for k in ("model",*FAILURES)} for r in run["models"]]))
        o.append("<h3>G2 development rank, not independent validation</h3>")
        if s["development_rank"]:
            h=s["development_rank"];o.append("<p>Selected "+safe(h["candidate"])+" | parent "+safe(h["parent_run"])+"</p>"+table(h["stats"]))
        else:o.append("<p>UNKNOWN / no hypothesis receipt</p>")
    return text+"".join(o)+"</section>"

# P234-238: read-only projection of independent bounded technical campaigns.
# No scheduler, lease mutation, fit, raw path display or worker attestation.
CAMPAIGN_SCOPE = "Exact local technical ledger; public historical or synthetic fixture; observed process telemetry is caller-pinned, not OS attestation"
PROCESS_SCHEMA = "APE.CampaignProcessObservation.v1"

def _campaign_process(entry,*,batch,checkpoint,now):
    if entry is None:return None
    if type(entry) is not dict or set(entry)!={"path","sha256"}:
        raise ValueError("exact process observation pin required")
    path=Path(entry["path"])
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=MAX_BYTES:
        raise ValueError("bounded regular process observation required")
    raw=path.read_bytes();v=_pinned_json(raw,entry["sha256"])
    fields={"schema","batch_sha256","checkpoint_sha256","pid","started_at","ended_at",
            "elapsed_ms","cpu_ms","peak_rss_bytes","queue_wait_ms","exit_code"}
    if type(v) is not dict or set(v)!=fields or v["schema"]!=PROCESS_SCHEMA or (v["batch_sha256"],v["checkpoint_sha256"])!=(batch,checkpoint):
        raise ValueError("process observation does not identify actual checkpoint")
    start,end=_utc(v["started_at"]),_utc(v["ended_at"])
    if start>=end or end>now:raise ValueError("invalid process observation chronology")
    pid=_integer(v["pid"]);elapsed=_integer(v["elapsed_ms"])
    if not 1<=pid<2**32 or abs((end-start).total_seconds()*1000-elapsed)>2000:
        raise ValueError("process identity or wall/monotonic mismatch")
    for k in ("cpu_ms","peak_rss_bytes","queue_wait_ms"):
        if v[k] is not None:_integer(v[k])
    if type(v["exit_code"]) is not int:raise ValueError("process exit code not observed")
    if _sha(path.read_bytes())!=entry["sha256"]:raise ValueError("process observation changed during read")
    return {"observation_bytes_sha256":entry["sha256"],"pid":pid,
            "started_at":start.isoformat(),"ended_at":end.isoformat(),"elapsed_ms":elapsed,
            "cpu_ms":v["cpu_ms"],"peak_rss_bytes":v["peak_rss_bytes"],"queue_wait_ms":v["queue_wait_ms"],
            "exit_code":v["exit_code"],"evidence_scope":"CALLER_PINNED_PROCESS_OBSERVATION_NOT_ATTESTED"}

def read_technical_campaign_projection(entries,*,as_of,stale_hours=24):
    """Independently reconstruct technical ledgers at their retained exact code.
    Every entry is a quiescent local snapshot, not a live process or scheduler.
    No caller-supplied counts, job status, source labels or report totals trusted.
    """
    import sqlite3
    from contextlib import closing
    from . import research_supervisor_v2 as supervisor
    from . import research_benchmark_jobs_v1 as tech
    from .core import code_fingerprint
    if type(entries) is not list or not 1<=len(entries)<=12:raise ValueError("bounded campaign snapshot list required")
    if type(stale_hours) is not int or not 1<=stale_hours<=8760:raise ValueError("invalid freshness window")
    now=_utc(as_of);runtime=code_fingerprint();batches=set();intents=set();campaigns=[]
    for e in entries:
        base={"path","sha256","checkpoint_sha256","code_sha256","observed_at"}
        if type(e) is not dict or set(e) not in (base,base|{"process"}):raise ValueError("exact campaign snapshot pins required")
        for k in ("sha256","checkpoint_sha256","code_sha256"):digest(e[k])
        if e["code_sha256"]!=runtime:raise ValueError("exact retained campaign runtime required")
        when=_utc(e["observed_at"]);age=(now-when).total_seconds()
        if age<0:raise ValueError("future campaign readback")
        path,raw_sha=_snapshot_bytes(e["path"])
        if raw_sha!=e["sha256"]:raise ValueError("campaign raw pin mismatch")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            if conn.execute("PRAGMA query_only").fetchone()!=(1,):raise ValueError("query-only unavailable")
            conn.execute("BEGIN");p,s=supervisor._state(conn)
            if p["version"]!=tech.VERSION:raise ValueError("technical campaign only; use transfer projection separately")
            cp=tech.checkpoint(p,s)
            if cp["checkpoint_sha256"]!=e["checkpoint_sha256"] or p["code_sha256"]!=runtime:raise ValueError("campaign checkpoint pin mismatch")
            batch=cp["batch_sha256"]
            if batch in batches:raise ValueError("duplicate campaign batch")
            batches.add(batch)
            controls=Counter(parse_json(raw)["kind"] for (raw,) in conn.execute("SELECT payload FROM loop_events ORDER BY seq"))
            if sum(controls.values())!=cp["event_count"]:raise ValueError("event count mismatch")
            jobs=[];actual_fits=elapsed=cpu=0
            for j,item in zip(p["jobs"],p["items"]):
                ident=digest(j["job_id"]);intent=digest(j["run_intent_sha256"])
                if intent in intents:raise ValueError("duplicate research fit intent across campaigns")
                intents.add(intent);r=s["receipts"].get(ident);failed=s["failures"].get(ident)
                active=bool(s["active"] and s["active"]["job"]["job_id"]==ident)
                done=set(s["receipts"]);deps=set(j["dependencies"])
                if r:
                    phase="COMPLETE";run=_ledger_benchmark(r["result"])
                    # The supervisor replay already independently rebuilt these
                    # comparison groups from the exact paired rows. Keep groups
                    # separate; compare a common cohort only; no default choice.
                    rank=[]
                    for g in r["result"]["comparison_groups"]:
                        rows=[{"candidate":x["candidate_id"],"common_count":_integer(x["common_count"]),
                            "paired_count":_integer(x["paired_count"]),"fallback":_integer(x["fallback"]),
                            "common_loss":None if x["common_candidate_loss"] is None else _num(x["common_candidate_loss"]),
                            "common_baseline_loss":None if x["common_baseline_loss"] is None else _num(x["common_baseline_loss"]),
                            "common_adverse":_integer(x["common_adverse"])} for x in g["candidates"]]
                        rows.sort(key=lambda x:(x["common_loss"] is None,x["common_loss"] or 0,x["candidate"]))
                        rank.append({"group_sha256":fingerprint({k:g[k] for k in ("series_id","target_definition","horizon_seconds","representation","shape_sha256","metric")}),
                            "metric":g["metric"],"common_count":len(g["common_target_ids"]),"rows":rows})
                    run["common_cohort_rank"]=rank
                    actual_fits+=run["actual_fits"];elapsed+=_integer(r["elapsed_ms"]);cpu+=_integer(r["cpu_ms"])
                    receipt=digest(r["receipt_id"])
                    if cp["receipts"].get(ident)!=receipt:raise ValueError("campaign receipt pin mismatch")
                else:
                    phase="UNKNOWN_EFFECT" if failed else "RUNNING" if active else "READY" if cp["next_job"]==j else "BLOCKED_PARENT" if deps&set(s["failures"]) else "WAIT_PARENT" if not deps<=done else "NOT_RUN"
                    run=None;receipt=None
                source=item["source"];reg=source["registry_record"]
                jobs.append({"job_id":ident,"run_intent_sha256":intent,"parents":[digest(x) for x in j["dependencies"]],
                    "scope":j["scope"],"state":phase,"reserved_fit_capacity":j["fits"],"reserved_seconds_capacity":j["seconds"],
                    "actual_fits":None if r is None else run["actual_fits"],
                    "elapsed_ms":None if r is None else r["elapsed_ms"],"cpu_ms":None if r is None else r["cpu_ms"],
                    "receipt_id":receipt,"source":{**_source_projection(source),
                        "semantic_sha256":digest(reg["semantic_sha256"]),
                        "source_family_sha256":fingerprint(reg["semantics"]["source_family"])},
                    "run":run})
            if (actual_fits!=cp["actual_fits_completed"] or elapsed!=cp["elapsed_ms_completed"] or actual_fits>cp["reserved_fits"]
                or len(s["receipts"])+len(s["failures"])+int(bool(s["active"]))!=cp["reserved_jobs"]):
                raise ValueError("campaign completed/reserved counters differ")
            obs=_campaign_process(e.get("process"),batch=batch,checkpoint=cp["checkpoint_sha256"],now=now)
            if obs is not None:
                if _utc(obs["ended_at"])>when:raise ValueError("process completed after snapshot readback")
                if obs["elapsed_ms"]+2000<elapsed or (obs["cpu_ms"] is not None and obs["cpu_ms"]+2000<cpu):
                    raise ValueError("process measurement contradicts completed ledger handlers")
            campaigns.append({"snapshot_sha256":raw_sha,"code_sha256":runtime,"observed_at":when.isoformat(),
                "freshness":"STALE_READBACK" if age>stale_hours*3600 else "VERIFIED_READBACK",
                "batch_sha256":batch,"checkpoint_sha256":cp["checkpoint_sha256"],"status":cp["status"],
                "jobs":jobs,"budget":p["budget"],"reserved":{"jobs":cp["reserved_jobs"],"fits":cp["reserved_fits"],"seconds":cp["reserved_seconds"]},
                "actual_completed_fits":actual_fits,"elapsed_handler_ms_completed":elapsed,"cpu_ms_completed":cpu,
                "unresolved_usage":"UNKNOWN" if s["active"] or s["failures"] else "NO_ACTIVE_OR_UNKNOWN_EFFECT",
                "control_counts":dict(sorted(controls.items())),"resource_observation":{
                    "available_workers":cp["resource_observation"]["available_workers"],
                    "sampled_free_memory_bytes":cp["resource_observation"]["sampled_free_memory_bytes"]},
                "process":obs})
        if _snapshot_bytes(path)[1]!=raw_sha:raise ValueError("campaign snapshot changed during read")
    overlap=[]
    # Only caller observed process intervals. Never infer overlap from arbitrary
    # ledger timestamps, lease durations or summed cooperative budgets.
    for i,a in enumerate(campaigns):
        for b in campaigns[i+1:]:
            x,y=a["process"],b["process"]
            if x is None or y is None:continue
            start=max(_utc(x["started_at"]),_utc(y["started_at"]))
            end=min(_utc(x["ended_at"]),_utc(y["ended_at"]))
            if start<end:
                if x["pid"]==y["pid"]:raise ValueError("same PID overlapping campaign observations")
                overlap.append({"first_batch":a["batch_sha256"],"second_batch":b["batch_sha256"],
                    "overlap_ms":int((end-start).total_seconds()*1000),
                    "job_scopes":sorted(set(j["scope"] for c in (a,b) for j in c["jobs"])),
                    "evidence_scope":"CALLER_OBSERVED_PROCESS_OVERLAP_NOT_SCIENTIFIC_INDEPENDENCE"})
    body={"version":"APE.OperationalDashboard.v3.TechnicalCampaigns","as_of":now.isoformat(),
        "scope":CAMPAIGN_SCOPE,"campaigns":campaigns,"observed_process_overlap":overlap,
        "process_coverage":{"observed":sum(c["process"] is not None for c in campaigns),"total":len(campaigns)},
        "scientific_independence":"NOT_ESTABLISHED","formal_gate_advanced":False,"live_forecast_history":"UNKNOWN_NOT_ACCESSED"}
    return {**body,"dashboard_sha256":fingerprint(body)}

def render_technical_campaign_dashboard(entries,*,as_of,expected_sha256,stale_hours=24):
    """Render only reconstructed exact pins, not arbitrary resealed caller JSON."""
    digest(expected_sha256)
    report=read_technical_campaign_projection(entries,as_of=as_of,stale_hours=stale_hours)
    if report["dashboard_sha256"]!=expected_sha256:raise ValueError("campaign dashboard pin mismatch")
    def safe(v):return html.escape(str(v))
    def table(rows):
        if not rows:return "<p>UNKNOWN / no rows</p>"
        keys=list(rows[0])
        return "<table><tr>"+"".join("<th>"+safe(k)+"</th>" for k in keys)+"</tr>"+"".join(
            "<tr>"+"".join("<td>"+safe(row[k])+"</td>" for k in keys)+"</tr>" for row in rows)+"</table>"
    parts=["<!doctype html><meta charset=utf-8><title>APE Campaign Dashboard</title>",
        "<style>body{font:15px system-ui;background:#102030;color:#ecf6fa;margin:22px}section{background:#173349;border-radius:12px;padding:18px;margin:14px 0}h2{color:#8ce3d1}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:5px;border-bottom:1px solid #536b7b;overflow-wrap:anywhere}small,p{overflow-wrap:anywhere}.warn{color:#ffd18c}</style>",
        "<h1>APE | bounded offline research campaigns</h1><p>"+safe(report["scope"])+"</p>",
        "<p class=warn>Historical research and fixtures only. No production, prospective or gate promotion. Process observations are not attested; no scientific independence inferred.</p>",
        "<section><h2>Process coverage and observed overlaps</h2><p>"+safe(report["as_of"])+" | "+safe(report["process_coverage"])+"</p>",
        table(report["observed_process_overlap"]),"</section>"]
    for c in report["campaigns"]:
        parts.append("<section><h2>"+safe(c["status"])+" | "+safe(c["freshness"])+"</h2>")
        parts.append("<small>Batch "+safe(c["batch_sha256"])+" | checkpoint "+safe(c["checkpoint_sha256"])+" | bytes "+safe(c["snapshot_sha256"])+"</small>")
        for k in ("observed_at","budget","reserved","actual_completed_fits","elapsed_handler_ms_completed","cpu_ms_completed","unresolved_usage","control_counts","resource_observation","process"):
            value=c[k] if c[k] is not None else "UNKNOWN_NOT_OBSERVED";parts.append("<p>"+safe(k)+": "+safe(value)+"</p>")
        parts.append(table([{k:j[k] for k in ("scope","state","actual_fits","elapsed_ms","cpu_ms")} for j in c["jobs"]]))
        for j in c["jobs"]:
            parts.append("<details><summary>Exact job, parent, receipt and source pins</summary><p>"+safe({k:j[k] for k in ("job_id","parents","receipt_id","source")})+"</p></details>")
            if j["run"] is not None:
                parts.append("<h3>Per-job benchmark | "+safe(j["scope"])+"</h3>")
                for k,v in j["run"].items():
                    if k=="common_cohort_rank":continue
                    if k!="models":parts.append("<p>"+safe(k)+": "+safe(v)+"</p>")
                parts.append(table(j["run"]["models"]))
                for g in j["run"]["common_cohort_rank"]:
                    parts.append("<h3>Descriptive same-cohort ranking (lower loss better; no automatic selection)</h3><p>"+safe(g["metric"])+" | common n="+safe(g["common_count"])+"</p>"+table(g["rows"]))
        parts.append("</section>")
    return "".join(parts)
