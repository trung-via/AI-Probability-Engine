"""Opt-in bounded retrospective research for a one-day temperature event.

Uses the existing count Supervisor (0/1 incidence) and an independent
geographic transfer. Never replaces the baseline probability or reads the
query outcome. Not a live forecast or scientific confirmation.
"""
from datetime import date,timedelta
from pathlib import Path
import json
import re
import sqlite3
from .core import canonical_json,fingerprint,code_fingerprint
from . import probability_question_v2 as q
from . import research_supervisor_v2 as supervisor
from .research_memory import verify_research_memory
from .research_supervisor_v1 import source_binding
from .source_registry_v1 import seal_source

VERSION="APE.QuestionResearch.v2"
PREREG="https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8151026534"
A_START=date(2016,1,1)
B_START=date(2019,1,4)
N=120
LAG=30
STEP=7
REVISION="retrospective-archive-v2"
CANDIDATES=["recent","seasonal_empirical","development_recent"]
BUDGET={"jobs":4,"fits":2000,"seconds":240}
SECONDS={k:60 for k in supervisor.JOBS}
OPTIONS={"period_seconds":364*86400,"decay":0.8,"beta_concentration":4.0,
         "fixed_trial_definitions":[],"bounded_count_definitions":[],"composition_rules":{}}
def _config(candidates):
    return {"train_origins":52,"development_origins":13,"step_origins":1,
            "expanding":False,"recent_sizes":[8],"max_fit_attempts":1,"candidates":list(candidates)}
def _eligible(e):
    return (e["place"] in ("BER","DE_BILT") and e["variable"] in
            ("temperature_mean","temperature_min","temperature_max") and e["aggregation"]=="daily"
            and e["horizon"]==1 and date.fromisoformat(e["origin"])>=B_START+timedelta(days=STEP*(N-1)+2+LAG))
def _definition(e):
    return "Qresearch incidence 0/1: "+fingerprint({k:v for k,v in e.items() if k not in ("place","origin")})
def _meta(root,e,arm):
    # B metadata only until frozen G2: never call source_data on B here.
    manifest=json.loads((root/"sources.json").read_bytes(),object_pairs_hook=q.unique)
    if manifest.get("schema")!="APE.P300.C.SourcePack.v2":raise ValueError("source pack retired or invalid")
    ent=manifest["sources"][e["place"]]; family,name,url,license,lag=q.SOURCES[e["place"]]
    if (ent["family"],ent["source_url"],ent["lag_days"])!=(family,url,lag):raise ValueError("source identity differs")
    sem={"source_family":family,"dataset_id":name,"cohort_id":VERSION+":"+arm,
         "target_definition":_definition(e),"units":"daily binary incidence count (0 or 1)",
         "timezone":"UTC","revision_policy":"latest retained archive, not PIT",
         "availability_basis":"Common conservative 30-day proxy after target end; not authenticated historical vintage",
         "frequency":"daily event, weekly sampled origins",
         "transformation_id":fingerprint({"version":VERSION,"place":e["place"],"normalized":ent["normalized"],
                                          "raw":ent["raw"],"normalization":ent["normalization"],"definition":_definition(e)})}
    return ent,sem,url,license
def _build(root,e,arm,candidates):
    ent,sem,url,license=_meta(root,e,arm)
    vals,raw,source=q.source_data(root,e)
    start=A_START if arm=="A" else B_START
    targets=[];obs=[]
    for i in range(N):
        d=start+timedelta(days=i*STEP);t=d+timedelta(days=1);end=t+timedelta(days=1)
        y=q.label(e,vals,d)
        ident=VERSION+"-"+arm+"-"+d.isoformat()
        targets.append({"target_id":ident,"series_id":"incidence","target_definition":_definition(e),
            "origin":q.iso(d),"target_start":q.iso(t),"target_end":q.iso(end),"horizon_seconds":172800,
            "spec":{"kind":"count","max_count":1}})
        obs.append({"target_id":ident,"revision_id":REVISION,"label":y,
                    "available_at":q.iso(end+timedelta(days=LAG)) if y is not None else None})
    payload={"config":_config(candidates),"provenance":{"source_url":url,"license":license,"timezone":"UTC",
                "availability_basis":sem["availability_basis"]},"targets":targets,"observations":obs,
             "reconciled_at":q.iso(date.fromisoformat(e["origin"])),"algorithm_options":OPTIONS}
    record=seal_source({"semantics":sem,"source_url":url,"license":license,"snapshot_sha256":q.sha(raw),
      "snapshot_bytes":raw.stat().st_size,"format":"CSV","adapter":"P300-C corrected header-map normalized archive",
      "published_at":None,"availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":PREREG,
      "retention":"ALLOWED"})
    binding=source_binding(payload,source_url=url,license=license,raw_path=raw,raw_sha256=record["snapshot_sha256"],
                           raw_size=record["snapshot_bytes"],reference=PREREG,registry_record=record)
    return payload,binding,raw
def _stages(cp,receipts):
    active=(cp.get("active_job") or {}).get("job") or {}
    unresolved=next((k for k in supervisor.JOBS if k not in receipts),None)
    rows=[]
    for k in supervisor.JOBS:
        r=receipts.get(k)
        state="EXECUTED" if r else "SKIPPED" if cp["status"]=="REJECTED" else "UNAVAILABLE"
        if not r and cp["status"] in ("RUNNING","UNKNOWN") and (active.get("kind")==k or (not active and unresolved==k)):
            state="UNAVAILABLE"  # an uncertain effect is not a failure or a retry grant
        out={"kind":k,"state":state,"receipt_id":r["receipt_id"] if r else None,
             "reason":None if r else "UNKNOWN_NO_REPLAY" if cp["status"]=="UNKNOWN" and unresolved==k else cp["status"],"elapsed_ms":r["elapsed_ms"] if r else None,
             "input_ids":r["job"]["parents"] if r else [],"output_id":r["receipt_id"] if r else None}
        if r and k in ("G2_HYPOTHESIS","MEMORY"):out["decision"]=r["result"].get("decision")
        rows.append(out)
    return rows
def _freeze_pins(cp,ident):
    return {"job_id":ident,"checkpoint_sha256":cp["checkpoint_sha256"],
            "hypothesis_sha256":fingerprint(cp["hypothesis"])}

def _checked_freeze(binding,cp,ident):
    if type(binding) is not dict or set(binding)!={"url","job_id","checkpoint_sha256","hypothesis_sha256"}:
        raise ValueError("explicit frozen job/checkpoint/hypothesis binding required")
    ref=binding["url"]
    if type(ref) is not str or not re.fullmatch(r"https://github\.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-[0-9]+",ref):
        raise ValueError("invalid research freeze reference")
    if cp["status"]!="WAIT_DATA" or any(binding[k]!=v for k,v in _freeze_pins(cp,ident).items()):
        raise ValueError("stale or different frozen research intent")
    return binding

def ask_research(question,data_dir,job_dir,*,run=True,freeze_ref=None):
    parsed=q.parse_question(question);out=q.result_base(question,parsed);e=parsed["event"]
    out.update(mode="PUBLIC_HISTORICAL_RESEARCH_ONLY",research=None)
    if parsed["status"]!="PARSED":out["answer_vi"]=q.message_for(parsed["reason"]);return out
    out["as_of"]=q.iso(date.fromisoformat(e["origin"]))
    if not _eligible(e):
        out.update(status="ABSTAIN",reason="RESEARCH_SCOPE_UNSUPPORTED",
          answer_vi="Opt-in research only supports a one-day BER/DE_BILT temperature event with mature historical transfer; use baseline separately.")
        return out
    root=Path(data_dir)
    try:
        mem=json.loads((root/"research-memory.json").read_bytes(),object_pairs_hook=q.unique)
        verify_research_memory(mem)
        p,s,raw=_build(root,e,"A",CANDIDATES)
        other={**e,"place":"BER" if e["place"]=="DE_BILT" else "DE_BILT"}
        ent,sem,url,license=_meta(root,other,"B")
        transfer={"source_url":url,"definition":_definition(e),
          "shapes":[canonical_json({"horizon_seconds":172800,"spec":{"kind":"count","max_count":1}})],
          "series_id":"incidence","expected_semantics":sem,"origin_start":q.iso(B_START),
          "target_end":q.iso(B_START+timedelta(days=(N-1)*STEP+2)),"target_count":N,
          "origin_step_seconds":STEP*86400,"target_start_offset_seconds":86400,"target_width_seconds":86400,
          "availability_lag_seconds":LAG*86400,"revision_id":REVISION,"preregistration_ref":PREREG,
          "minimum_pairs":20,"min_improvement":0.0}
        expected=supervisor.prepare(p,s,mem,transfer=transfer,budget=BUDGET,job_seconds=SECONDS)
    except (ValueError,OSError,TypeError,KeyError):
        out.update(status="ABSTAIN",reason="RESEARCH_SOURCE_OR_MEMORY_UNAVAILABLE",
                   answer_vi="Verified historical source or memory pack unavailable; no research job created.")
        return out
    out["source"]={"development":s["registry_record"]["semantics"],"transfer":sem}
    ident=fingerprint({"mode":VERSION,"event":e,"manifest":expected["batch_sha256"],"code":code_fingerprint()})
    directory=Path(job_dir);ledger=directory/(ident+".sqlite")
    out["job"]={"job_id":ident,"ledger_path":str(ledger),"checkpoint_sha256":None,"receipt_ids":{}}
    if not ledger.exists():
        if freeze_ref is not None and run:raise ValueError("freeze binding requires an existing research job")
        if not run:
            out.update(status="READY",reason=None,answer_vi="Historical research ready; no job created.");return out
        directory.mkdir(parents=True,exist_ok=True)
        try:cp=supervisor.initialize(ledger,p,s,mem,transfer=transfer,budget=BUDGET,job_seconds=SECONDS,raw_path=raw)
        except FileExistsError:cp=supervisor.read_checkpoint(ledger)
    else:cp=supervisor.read_checkpoint(ledger)
    if cp["batch_sha256"]!=expected["batch_sha256"]:raise ValueError("research batch mismatch")
    if run:
        # First call may reach G2, but cannot attach a ref supplied before G2 was already recorded.
        if freeze_ref is not None:
            binding=_checked_freeze(freeze_ref,cp,ident)
            bp,bs,braw=_build(root,other,"B",[cp["hypothesis"]["candidate"]])
            cp=supervisor.attach_transfer(ledger,bp,bs,raw_path=braw,freeze_ref=binding["url"],
              freeze_hypothesis_sha256=binding["hypothesis_sha256"],expected_checkpoint_sha256=binding["checkpoint_sha256"])
        for _ in range(4):
            if cp["status"]!="READY":break
            cp=supervisor.run_next(ledger,expected_checkpoint_sha256=cp["checkpoint_sha256"])
    receipts=supervisor.read_receipts(ledger)
    out["job"].update(checkpoint_sha256=cp["checkpoint_sha256"],receipt_ids=cp["receipts"])
    research={"status":cp["status"],"stages":_stages(cp,receipts),"hypothesis":cp["hypothesis"],
              "transfer":{"place":other["place"],"attached":cp["transfer_attached"],"semantics":sem},
              "freeze_pins":_freeze_pins(cp,ident) if cp["status"]=="WAIT_DATA" else None,
              "memory":receipts.get("MEMORY",{}).get("result"),
              "actual_fits":cp["actual_fits_completed"],"event_count":cp["event_count"],
              "limitation":"Historical 0/1 count-method transfer only; no query label or numerical probability; external freeze reference caller-attested, not independently authenticated by this module."}
    out.update(status=cp["status"],reason=None if cp["status"]=="COMPLETE" else cp["status"],research=research,
               answer_vi="Nghiên cứu hồi cứu riêng; không thay xác suất baseline. "+cp["status"])
    return out
def ask_paired(question,data_dir,job_dir,*,run=True,research_selection=False):
    """Opt-in same-location paired historical probabilities.

    The existing baseline ask executes exactly one native technical job. The
    pair is a verified deterministic projection of its receipt, not a second
    Supervisor job, transfer score, or change to baseline probability.
    """
    from .paired_probability_v1 import derive,PairUnavailable,VERSION as PAIR_VERSION
    def unavailable(out,reason):
        job=out.get("job") or {}
        checkpoint=job.get("checkpoint") or {}
        event=out.get("event")
        source=out.get("source") or {}
        baseline=out.get("probability") if out.get("status")=="BASELINE" else None
        pair={"version":PAIR_VERSION,"status":"CANDIDATE_ABSTAIN" if baseline is not None else "UNAVAILABLE",
              "p_baseline":baseline,"p_candidate":None,"candidate_raw_p":None,"reason":reason,
              "cutoff":out.get("as_of") if baseline is not None else None,
              "event_sha256":fingerprint(event) if event is not None else None,
              "source_sha256":(source.get("normalized") or {}).get("sha256"),
              "receipt_id":job.get("receipt_id"),"checkpoint_sha256":checkpoint.get("checkpoint_sha256"),
              "model":None,"calibration":None,"validation":None,"uncertainty":None,
              "memory":{"status":"NOT_CALLED","reason":"No same-site Memory selection in this protocol",
                        "decision_changed":None,"p_before":None,"p_after":None}}
        out["paired_probability"]={**pair,"pair_sha256":fingerprint(pair)}
        return out
    try:
        out=q.ask(question,data_dir,job_dir,run=run)
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,sqlite3.Error,RuntimeError):
        out=q.result_base(question,q.parse_question(question))
        reason="PAIR_BASELINE_EFFECT_UNKNOWN_NO_REPLAY" if run else "PAIR_BASELINE_RECEIPT_INVALID"
        out.update(status="UNKNOWN_NO_REPLAY" if run else "ABSTAIN",reason=reason,
                   answer_vi=q.message_for(reason))
        out["mode"]="PUBLIC_HISTORICAL_PAIRED_ONLY"
        return unavailable(out,out["reason"])
    out["mode"]="PUBLIC_HISTORICAL_PAIRED_ONLY"
    if out["status"]!="BASELINE":
        return unavailable(out,out.get("reason") or out["status"])
    try:
        # Existing native read verifies source, immutable checkpoint events,
        # report/receipt and exact code; no query labels are acquired here.
        receipts=supervisor.read_receipts(Path(out["job"]["ledger_path"]))
        if len(receipts)!=1:
            raise PairUnavailable("PAIR_RECEIPT_COUNT")
        receipt=next(iter(receipts.values()))
        if receipt["receipt_id"]!=out["job"]["receipt_id"]:
            raise PairUnavailable("PAIR_RECEIPT_MISMATCH")
        if out["event"]["place"]=="HCMC_ERA5_GRID":
            # The old UTC daily projection must not reinterpret ICT weekly
            # issuance dates or import a sampled-daily seasonal model.
            return unavailable(out,"WEEKLY_ICT_CANDIDATE_UNSUPPORTED")
        if research_selection:
            pair=derive(out["event"],out,receipt["result"],receipt["receipt_id"],research_selection=True)
            pair=_attach_memory_route(pair,out,receipt["result"])
        else:
            pair=derive(out["event"],out,receipt["result"],receipt["receipt_id"])
    except PairUnavailable as exc:
        return unavailable(out,str(exc))
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,sqlite3.Error,RuntimeError):
        return unavailable(out,"PAIR_RECEIPT_INVALID")
    out["paired_probability"]=pair
    out["status"]="PAIRED"
    out["answer_vi"] += (" So sanh hoi cuu cung su kien: baseline %.1f%%; ung vien da hieu chinh %.1f%%; "
                         "day la nghien cuu lich su, khong thay mo hinh mac dinh."
                         %(100*pair["p_baseline"],100*pair["p_candidate"]))
    return out

def _attach_memory_route(pair,out,report):
    """Read-only same-event Memory on/off; independent of selected A model.
    Uses only the already-verified native TRAIN, never a query label or transfer result.
    """
    from .paired_memory_v1 import route
    from datetime import datetime
    def day(value):
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        if parsed.utcoffset()!=timedelta(0) or (parsed.hour,parsed.minute,parsed.second,parsed.microsecond)!=(0,0,0,0):
            raise ValueError("sampled UTC daily Memory only")
        return parsed.date().isoformat()
    e=out["event"];history=[]
    for row in report["issuances"][-1]["source"]["train"]:
        history.append({"origin":day(row["target"]["origin"]),"available_at":day(row["available_at"]),"label":row["label"]})
    history.sort(key=lambda r:r["origin"])
    args=dict(event_id=fingerprint(e),family=fingerprint({k:v for k,v in e.items() if k!="origin"}),
              source_sha256=pair["source_sha256"],snapshot_sha256=pair["source_snapshot_sha256"],frequency="SAMPLED_DAILY_EVENT",
              catalog="COMMON", selection_brier=pair["research_selection"]["selection_brier"])
    try:
        off=route(history,e["origin"],mode="NONE",**args)
        on=route(history,e["origin"],mode="SELECTIVE",**args)
        if off["p_after"]!=on["p_before"] or off["used_model"]!=on["router_model"]:
            raise ValueError("different pre-Memory router baseline")
        memory={"status":"CALLED" if on["called"] else "NOT_CALLED","reason":on["reason"],
                "decision_changed":on["decision_changed"],"p_before":on["p_before"],"p_after":on["p_after"],
                "off_route":off,"on_route":on}
    except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
        # Safe no-Memory path retains verified numerical A model evidence.
        memory={"status":"NOT_CALLED","reason":"MEMORY_ROUTE_UNAVAILABLE:"+type(exc).__name__,
                "decision_changed":None,"p_before":None,"p_after":None,"off_route":None,"on_route":None}
    body={**{k:v for k,v in pair.items() if k!="pair_sha256"},"memory":memory}
    return {**body,"pair_sha256":fingerprint(body)}
