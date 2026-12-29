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

# Admissible research findings are advice, never labels or probabilities.
_FINDING_FIELDS={"finding_id","domain","scope","mechanism","status","evidence_sha256","available_at","reason","supersedes"}
_FINDING_STATES={"HYPOTHESIS","PROMISING","REPLICATED","REJECTED","SUPERSEDED"}
def seal_finding(body):
    if type(body) is not dict or set(body)!=_FINDING_FIELDS:raise ValueError("finding fields")
    if any(type(body[k]) is not str or not body[k].strip() for k in ("finding_id","domain","scope","mechanism","reason")):raise ValueError("finding identity")
    if type(body["status"]) is not str or body["status"] not in _FINDING_STATES or not _hex(body["evidence_sha256"]):raise ValueError("finding status/provenance")
    timestamp(body["available_at"])
    if body["supersedes"] is not None and (type(body["supersedes"]) is not str or not body["supersedes"] or body["supersedes"]==body["finding_id"]):raise ValueError("finding predecessor")
    return {**body,"sha256":fingerprint(body)}

def retrieve_findings(records,domain,scope,mechanism,cutoff,*,enabled=True):
    """Only past, scoped findings; cross-domain mechanisms are hypotheses, not transferred labels."""
    if type(enabled) is not bool or any(type(x) is not str or not x for x in (domain,scope,mechanism)):raise ValueError("finding query")
    if type(records) not in (list,tuple) or len(records)>4096:raise ValueError("finding records")
    when=timestamp(cutoff); seen={}; rejected=[]
    for rec in records:
        if type(rec) is not dict or set(rec)!=_FINDING_FIELDS|{"sha256"}:raise ValueError("unsealed finding")
        if seal_finding({k:v for k,v in rec.items() if k!="sha256"})["sha256"]!=rec["sha256"]:raise ValueError("finding hash mismatch")
        key=rec["finding_id"]
        if key in seen and rec!=seen[key]:raise ValueError("conflicting finding id")
        if key in seen:rejected.append([key,"DUPLICATE"])
        seen[key]=rec
    superseded=set()
    for rec in seen.values():
        prior=rec["supersedes"]
        if prior is None:continue
        if prior not in seen:raise ValueError("unknown predecessor")
        old=seen[prior]
        if (timestamp(old["available_at"])>=timestamp(rec["available_at"]) or any(old[k]!=rec[k] for k in ("domain","scope","mechanism"))):raise ValueError("invalid supersession")
        if timestamp(rec["available_at"])<when:superseded.add(prior)
    exact=[]; transfer=[]
    for key,rec in sorted(seen.items(),key=lambda item:(timestamp(item[1]["available_at"]),item[0])):
        if timestamp(rec["available_at"])>=when:reason="NOT_AVAILABLE"
        elif not enabled:reason="DISABLED"
        elif key in superseded or rec["status"]=="SUPERSEDED":reason="SUPERSEDED"
        elif rec["mechanism"]!=mechanism:reason="MECHANISM_MISMATCH"
        elif rec["domain"]==domain and rec["scope"]==scope:
            exact.append({**rec});continue
        elif rec["domain"]!=domain:
            transfer.append({"finding_id":key,"sha256":rec["sha256"],"mechanism":mechanism,"status":"HYPOTHESIS","origin_status":rec["status"],"reason":"Cross-domain mechanism only; fresh test required"});continue
        else:reason="SCOPE_MISMATCH"
        rejected.append([key,reason])
    # Contradictory evidence remains side-by-side; never select promotional status automatically.
    return {"exact":exact,"transfer":transfer,"rejected":rejected,"conflicting_exact":len({r["status"] for r in exact})>1,"automatic_dispatch":False}
