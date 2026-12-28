"""Pure opt-in research advice before p; no dispatch or data fetch."""
import random
import re
from .core import fingerprint, timestamp, finite_number
_FIELDS={"event_id","family","context","source_sha256","issue_sha256","issued_at","available_at","losses"}
def _hex(x):
    return isinstance(x,str) and re.fullmatch("[0-9a-f]{64}",x) is not None
def _vector(x):
    return type(x) is list and bool(x) and all(finite_number(v) and 0<=v<=1 for v in x)
def _losses(x):
    return type(x) is dict and bool(x) and all(isinstance(k,str) and k and finite_number(v) and 0<=v<=1 for k,v in x.items())
def seal_experience(body):
    """Structural binding only; caller authenticates source and issue receipts."""
    if type(body) is not dict or set(body)!=_FIELDS:raise ValueError("experience fields")
    if not all(isinstance(body[k],str) and body[k] for k in ("event_id","family")):raise ValueError("experience identity")
    if not _vector(body["context"]) or not _losses(body["losses"]):raise ValueError("experience values")
    if not all(_hex(body[k]) for k in ("source_sha256","issue_sha256")):raise ValueError("experience provenance")
    if timestamp(body["issued_at"])>=timestamp(body["available_at"]):raise ValueError("experience chronology")
    return {**body,"sha256":fingerprint(body)}
def choose_model(dev_losses,context,records,cutoff,*,mode="SELECTIVE",k=8,baseline="E",seed=20261229,event_id=""):
    """Records strictly available before cutoff; no mutation, no forecast."""
    if not _losses(dev_losses) or baseline not in dev_losses:raise ValueError("invalid dev losses or baseline")
    if type(context) is not dict or set(context)!={"family","features"} or not isinstance(context["family"],str) or not context["family"] or not _vector(context["features"]):raise ValueError("context")
    if mode not in {"BASELINE","NO_MEMORY","ALL","SELECTIVE","SHUFFLED"} or type(k) is not int or not 1<=k<=256 or type(seed) is not int or not isinstance(event_id,str):raise ValueError("mode")
    when=timestamp(cutoff)
    if type(records) not in (list,tuple) or len(records)>4096:raise ValueError("bounded records")
    eligible=[]; rejected=[]; seen={}
    for rec in records:
        if type(rec) is not dict or set(rec)!=_FIELDS|{"sha256"}:raise ValueError("unsealed record")
        body={key:v for key,v in rec.items() if key!="sha256"}
        if seal_experience(body)["sha256"]!=rec["sha256"]:raise ValueError("experience hash mismatch")
        eid=rec["event_id"]
        if eid in seen:
            if seen[eid]!=rec["sha256"]:raise ValueError("conflicting experience")
            rejected.append([eid,"DUPLICATE"]);continue
        seen[eid]=rec["sha256"]
        reason=None
        if eid==event_id:reason="SAME_EVENT"
        elif timestamp(rec["available_at"])>=when:reason="NOT_AVAILABLE"
        elif rec["family"]!=context["family"] or len(rec["context"])!=len(context["features"]):reason="CONTEXT_DOMAIN"
        elif set(rec["losses"])!=set(dev_losses):reason="MODEL_SET"
        elif mode in ("BASELINE","NO_MEMORY"):reason="DISABLED"
        if reason:rejected.append([eid,reason])
        else:eligible.append(rec)
    eligible.sort(key=lambda r:(timestamp(r["available_at"]),r["event_id"]))
    if mode=="SELECTIVE":eligible.sort(key=lambda r:(sum(abs(a-b) for a,b in zip(r["context"],context["features"])),r["event_id"]))
    elif mode=="SHUFFLED":random.Random(f"{seed}:{event_id}").shuffle(eligible)
    if mode in ("SELECTIVE","SHUFFLED"):
        rejected.extend([r["event_id"],"NOT_SELECTED"] for r in eligible[k:]);eligible=eligible[:k]
    merits={m:dev_losses[m]+(0.5*sum(max(-.15,min(.15,r["losses"][m]-r["losses"][baseline])) for r in eligible)/len(eligible) if eligible else 0) for m in dev_losses}
    selected=baseline if mode=="BASELINE" else min(merits,key=lambda m:(merits[m],m))
    return {"mode":mode,"chosen_model":selected,"merit":merits,"eligible":[[r["event_id"],r["sha256"]] for r in eligible],"rejected":rejected,"memory_snapshot_sha256":fingerprint(sorted(seen.items())),"automatic_dispatch":False}
