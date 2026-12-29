"""Bounded same-event historical Memory advice before selected p; read only."""
import re
from statistics import mean
from .core import fingerprint
from . import probability_candidate_v1 as c
from .sequential_research_memory import choose_model,seal_experience
SCHEMA="APE.PairedMemory.v1"
MODELS=("empirical","recent8_raw")
COMMON_SCHEMA="APE.PairedMemory.v2"
from .paired_probability_v1 import RESEARCH_MODELS as COMMON_MODELS, RESEARCH_MDE, model_catalog

def _sha(x):return type(x) is str and re.fullmatch("[0-9a-f]{64}",x) is not None
def _stamp(x):return x+"T00:00:00Z"
def _ps(rows,origin):
    # Existing model directly computes empirical/recent8 on exact native history.
    p=c.model_probabilities(rows,origin)
    return {"empirical":p["empirical"],"recent8_raw":p["recent8"]}
def _ctx(rows):
    y=[r["label"] for r in rows]
    return [(1+sum(y))/(len(y)+2),sum(a!=b for a,b in zip(y,y[1:]))/max(1,len(y)-1)]
def _finish(out):return {**out,"route_sha256":fingerprint(out)}
def route(history,origin,*,event_id,family,source_sha256,snapshot_sha256,frequency="SAMPLED_DAILY_EVENT",mode="SELECTIVE",fixed_at=None,catalog="LEGACY",selection_brier=None):
    """Reconstruct only prior mature OOS experience from verified caller history.

    No external record injection, query outcome, fit on current outcome or write.
    Historical reconstruction is not a native issued receipt or verified vintage.
    """
    if frequency!="SAMPLED_DAILY_EVENT":raise ValueError("unsupported Memory frequency")
    if not all(type(x) is str and x for x in (event_id,family)):raise ValueError("event binding")
    if not _sha(source_sha256) or not _sha(snapshot_sha256):raise ValueError("source/snapshot binding")
    if mode not in ("NONE","FIXED","SELECTIVE","SHUFFLED"):raise ValueError("Memory mode")
    if catalog not in ("LEGACY","COMMON") or (catalog=="LEGACY" and selection_brier is not None):raise ValueError("Memory catalog")
    common=catalog=="COMMON"
    models=COMMON_MODELS if common else MODELS
    if selection_brier is not None:
        import math
        if type(selection_brier) is not dict or set(selection_brier)!=set(models) or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in selection_brier.values()):raise ValueError("common development scores")
    def ps(rows,t):return model_catalog(rows,t)["model_probabilities"] if common else _ps(rows,t)
    def selected(scores):
        choice=min(models,key=lambda m:scores[m]);return choice if scores["empirical"]-scores[choice]>=RESEARCH_MDE else "empirical"
    if len(history)>2048:raise ValueError("bounded historical sample")
    c.validate_history(history,origin)
    if fixed_at is not None and c._day(fixed_at)>c._day(origin):raise ValueError("future fixed boundary")
    binding={"schema":COMMON_SCHEMA if common else SCHEMA,"event_id":event_id,"family":family,"source_sha256":source_sha256,
      "snapshot_sha256":snapshot_sha256,"frequency":frequency,"as_of":origin,"mode":mode,
      "fixed_at":fixed_at,"history_sha256":fingerprint(history),"automatic_dispatch":False,
      "evidence_scope":"retrospective_reconstructed_OOS_not_native_issued_receipt","query_label_used":False}
    out={**binding,"called":False,"router_raw":None,"router_model":None,"proposed_model":None,"used_model":None,
      "p_before":None,"p_after":None,"p_changed":False,"decision_changed":False,"reason":"INSUFFICIENT_HISTORY",
      "memory_snapshot_sha256":None,"eligible":[],"rejected":[],"dev_brier":None,"advisory_no_memory":None,
      "dev_n":0,"eligible_records_n":0,"router_reason":None}
    if common:
        cat=model_catalog(history,origin) if history else None
        out.update(model_catalog=cat,model_probabilities=cat["model_probabilities"] if cat else None,
                   catalog_sha256=cat["catalog_sha256"] if cat else None,
                   selection_brier=selection_brier)
    if len(history)<24 or min(sum(r["label"] for r in history),sum(1-r["label"] for r in history))<3:return _finish(out)
    diag=c.diagnostics(history,origin)
    raw=c.routed_model(diag)
    router={"empirical":"empirical","recent8":"recent8_raw"}.get(raw,"empirical")
    p=ps(history,origin)
    if common and selection_brier is not None:
        router=selected(selection_brier)
        out["dev_brier"]=selection_brier
    out.update(router_raw=raw,router_model=router,used_model=router,p_before=p[router],p_after=p[router],
      router_reason=("COMMON_DEVELOPMENT_MDE" if common and selection_brier is not None else "SEASONAL_MONTH_NOT_ADMITTED_FOR_SAMPLED_DAILY" if raw=="seasonal_month" else "SAMPLE_COUNT_ROUTER"),
      reason="MODE_DISABLED" if mode=="NONE" else "INSUFFICIENT_MATURE_EXPERIENCE")
    if mode=="NONE" and (not common or selection_brier is not None):
        if common:out["dev_brier"]=selection_brier
        return _finish(out)
    # Same family binds source, sampled-daily semantics and model vocabulary.
    scope=fingerprint({"family":family,"source":source_sha256,"snapshot":snapshot_sha256,"frequency":frequency,"models":models})
    oos=[]
    for row in history:
        if row["available_at"]>=origin:continue
        prior=[x for x in history if x["origin"]<row["origin"] and x["available_at"]<row["origin"]]
        if len(prior)<20:continue
        prior_ps=ps(prior,row["origin"]);features=_ctx(prior)
        issue={"event":row["origin"],"scope":scope,"p":prior_ps,"prior":fingerprint(prior),"context":features}
        ident=scope+":"+row["origin"]
        rec=seal_experience({"event_id":ident,"family":scope,"context":features,"source_sha256":source_sha256,
          "issue_sha256":fingerprint(issue),"issued_at":_stamp(row["origin"]),"available_at":_stamp(row["available_at"]),
          "losses":{m:(prior_ps[m]-row["label"])**2 for m in models}})
        oos.append(rec)
    # Dev/fixed boundary depends only on explicit cutoff or chronological half
    # of mature records, never their score. Fixed snapshot comparison stays fixed.
    initial=[x for x in oos if fixed_at is None or x["available_at"]<_stamp(fixed_at)]
    mid=len(initial)//2
    if mid<8 or len(initial)-mid<8:return _finish(out)
    # Purge development records whose label was not available before first memory issuance.
    first=initial[mid]["issued_at"]
    dev=[r for r in initial[:mid] if r["available_at"]<first]
    if len(dev)<8:return _finish(out)
    dloss=selection_brier if selection_brier is not None else {m:mean(r["losses"][m] for r in dev) for m in models}
    if common:
        router=selected(dloss)
        out.update(router_model=router,used_model=router,p_before=p[router],p_after=p[router],
                   router_reason="COMMON_DEVELOPMENT_MDE",dev_brier=dloss,selection_brier=dloss)
    if mode=="NONE":return _finish(out)
    dev_ids={r["event_id"] for r in initial[:mid]}; tail=[r for r in (oos if mode!="FIXED" else initial) if r["event_id"] not in dev_ids and r["issued_at"]>=first]
    context={"family":scope,"features":_ctx(history)}
    off=choose_model(dloss,context,[],_stamp(origin),mode="NO_MEMORY",baseline="empirical",event_id=event_id)
    on=choose_model(dloss,context,tail,_stamp(origin),mode={"FIXED":"ALL","SELECTIVE":"SELECTIVE","SHUFFLED":"SHUFFLED"}[mode],
      baseline="empirical",k=8,event_id=event_id)
    proposed=on["chosen_model"]
    accepted=bool(on["eligible"] and proposed!=off["chosen_model"] and proposed!=router and on["merit"][proposed]<on["merit"][router])
    used=proposed if accepted else router
    reason=("MEMORY_CHANGED_ROUTING" if accepted else "NO_ELIGIBLE_EXPERIENCE" if not on["eligible"] else
       "ADVISORY_NO_MEMORY_RANK_UNCHANGED" if proposed==off["chosen_model"] else "ROUTER_ALREADY_SELECTED" if proposed==router else "MEMORY_PROPOSAL_NOT_BETTER")
    out.update(called=True,proposed_model=proposed,used_model=used,p_after=p[used],p_changed=p[used]!=p[router],
      decision_changed=used!=router,reason=reason,memory_snapshot_sha256=on["memory_snapshot_sha256"],
      eligible=on["eligible"],rejected=on["rejected"],dev_brier=dloss,advisory_no_memory=off["chosen_model"],
      dev_n=len(dev),eligible_records_n=len(on["eligible"]),merit=on["merit"],context=context["features"])
    return _finish(out)
