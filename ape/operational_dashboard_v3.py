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
