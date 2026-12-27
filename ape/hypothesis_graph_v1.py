"""Advisory hypothesis/condition projection from immutable research inputs.

No filesystem writes, ledger schema, fitting, dispatch, or gate authority.
Observation/evidence pointers are caller-declared and externally pinned only.
"""
import math
from .core import canonical_json, fingerprint, parse_json
from .research_memory import verify_research_memory, rank_research_proposals, research_replay_key

VERSION = "APE.HypothesisGraph.v1"
RULES = {
    "dispersion": ("dispersion_ratio", lambda v: v != 1,
        "Train count dispersion differs from Poisson mean; evaluate count-law alternatives",
        "No paired proper-loss advantage over compatible empirical/Poisson alternatives",
        "Is a compatible count model useful?"),
    "class_error": ("class_loss_gap", lambda v: v != 0,
        "Class-specific losses differ; inspect calibration and rare-event cost",
        "Fresh class-stratified paired evaluation fails to improve decision-relevant error",
        "Is separate class-aware treatment useful?"),
    "drift": ("drift_delta", lambda v: v != 0,
        "Observed train/development distribution changes; test causal pre-outcome state detection",
        "Frozen detector/selector fails on new regimes or harms stable/null controls",
        "Is a train-only conditional selector useful?"),
    "cycle": ("cycle_loss_gain", lambda v: v > 0,
        "Development seasonal comparator improves loss; test persistence against nonseasonal baseline",
        "Fresh time-blocked data do not support the predeclared seasonal advantage",
        "Is seasonal structure useful outside development?"),
    "coverage": ("coverage_gap", lambda v: v != 0,
        "Observed coverage differs from target; investigate missingness and calibration separately",
        "Fresh eligible matched cohort does not improve coverage without adverse proper loss",
        "Is an eligibility/calibration repair useful?"),
    "transfer": ("transfer_loss_delta", lambda v: v != 0,
        "Transfer scores differ; test independent domain without selecting on the comparison",
        "A frozen candidate lacks paired advantage on independently chosen source",
        "Is the declared candidate transferable?"),
}
METRICS = {a[0] for a in RULES.values()}
CRITIC = {"strong_baseline", "no_leakage", "sample_scope_declared", "multiplicity_declared",
          "negative_evidence_retained", "independent_counterevidence"}
PACKET = {"family", "method", "cohort", "dataset_sha256", "feature_sha256", "model_sha256",
          "experiment_sha256", "protocol_sha256", "evidence_sha256", "paired_count", "metrics",
          "critics", "scope", "cost_units", "material_novelty", "novelty_reason"}
MAX_ROWS = 64


def _digest(v):
    if type(v) is not str or len(v) != 64 or any(c not in "0123456789abcdef" for c in v):
        raise ValueError("invalid external digest")
    return v


def _text(v):
    if type(v) is not str or not v.strip() or len(v) > 1000:
        raise ValueError("invalid bounded text")
    return v


def _int(v,lo,hi):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError("invalid bounded integer")
    return v


def _number(v):
    if type(v) not in (float,int) or not math.isfinite(v) or abs(v)>1e12:
        raise ValueError("invalid bounded metric")
    return v


def _norm(v): return " ".join(v.casefold().split())


def _packet(packet, expected):
    if type(packet) is not dict or set(packet)!=PACKET:
        raise ValueError("unexpected observation fields")
    if fingerprint(packet)!=_digest(expected):
        raise ValueError("observation differs from externally supplied pin")
    for k in ("dataset_sha256","feature_sha256","model_sha256","experiment_sha256","protocol_sha256","evidence_sha256"):
        _digest(packet[k])
    for k in ("family","method","cohort","novelty_reason"): _text(packet[k])
    if packet["scope"] not in ("DEVELOPMENT_DIAGNOSTIC","HISTORICAL_REFERENCE","SYNTHETIC_OFFLINE"):
        raise ValueError("unsupported advisory scope")
    if type(packet["material_novelty"]) is not bool: raise ValueError("novelty declaration required")
    _int(packet["paired_count"],0,10**8); _int(packet["cost_units"],1,10000)
    metrics=packet["metrics"]
    if type(metrics) is not dict or set(metrics)!=METRICS: raise ValueError("unexpected metrics")
    for k,v in metrics.items():
        if v is None: continue
        _number(v)
        if k=="dispersion_ratio" and v<0: raise ValueError("negative dispersion")
        if k=="coverage_gap" and not -1<=v<=1: raise ValueError("invalid coverage gap")
    if packet["paired_count"]==0 and any(v is not None for v in metrics.values()):
        raise ValueError("measured metrics without paired count")
    c=packet["critics"]
    if type(c) is not dict or set(c)!=CRITIC or any(v is not None and type(v) is not bool for v in c.values()):
        raise ValueError("unexpected critic flags")
    return parse_json(canonical_json(packet))


def propose_hypotheses(memory, observations, *, expected_memory_sha256, expected_observation_sha256s):
    """Deterministic projection; external pins do not prove provenance or causal truth.

    Underlying source receipts remain in existing Memory / supervisor ledger;
    graph only references them. Duplicate projection is rejected before output.
    """
    m=verify_research_memory(memory)
    if m["memory_sha256"]!=_digest(expected_memory_sha256):
        raise ValueError("wrong external Memory pin")
    if (type(observations) not in (list,tuple) or not 1<=len(observations)<=MAX_ROWS
        or type(expected_observation_sha256s) not in (list,tuple)
        or len(observations)!=len(expected_observation_sha256s)):
        raise ValueError("bounded pinned observations required")
    nodes={}; edges=set(); hypotheses=[]; seen=set(); experiment_seen=set()
    def node(kind,identity,detail=None):
        key=fingerprint({"kind":kind,"identity":identity})
        record={"id":key,"kind":kind,"identity":identity,"detail":detail}
        if key in nodes and nodes[key]!=record: raise ValueError("inconsistent duplicate graph node")
        nodes[key]=record;return key
    def edge(a,relation,b):edges.add((a,relation,b))
    for p,pin in zip(observations,expected_observation_sha256s):
        p=_packet(p,pin)
        # Semantic identity independent of editable narrative/priority/claimed evidence.
        ctx=tuple(_norm(p[k]) for k in ("family","method","cohort"))
        semantic=fingerprint({"context":ctx,"dataset":p["dataset_sha256"],"feature":p["feature_sha256"],
                              "model":p["model_sha256"],"experiment":p["experiment_sha256"],
                              "protocol":p["protocol_sha256"]})
        experiment_key=(p["dataset_sha256"],p["feature_sha256"],p["model_sha256"],p["experiment_sha256"],p["protocol_sha256"])
        if semantic in seen or experiment_key in experiment_seen: raise ValueError("duplicate observation context")
        experiment_seen.add(experiment_key)
        seen.add(semantic)
        ds=node("DATASET",p["dataset_sha256"]); feat=node("FEATURE",p["feature_sha256"])
        model=node("MODEL",p["model_sha256"]); exp=node("EXPERIMENT",p["experiment_sha256"])
        ev=node("EVIDENCE",p["evidence_sha256"])
        obs=node("OBSERVATION",pin,{"scope":p["scope"],"paired_count":p["paired_count"],"metrics":p["metrics"],
                                    "critics":p["critics"],"provenance":"CALLER_PINNED_DECLARATION"})
        edge(ds,"HAS_FEATURE",feat);edge(model,"TESTED_IN",exp);edge(exp,"USES_DATASET",ds)
        edge(exp,"USES_PROTOCOL",node("PROTOCOL",p["protocol_sha256"]))
        edge(exp,"HAS_EVIDENCE",ev);edge(ev,"MOTIVATES_OBSERVATION",obs)
        for rule,(metric,condition,hyp,null,decision) in RULES.items():
            v=p["metrics"][metric]
            if v is None or not condition(v): continue
            meth=p["method"]+":"+rule
            identity={"context":[ctx[0],_norm(meth),ctx[2]],"rule":rule,"dataset":p["dataset_sha256"]}
            hid=node("HYPOTHESIS",identity,{"text":hyp,"null":null,"falsification":null,"decision":decision})
            if any(h["hypothesis_id"]==hid for h in hypotheses):
                raise ValueError("duplicate hypothesis context")
            same=[rec for rec in m["records"] if [_norm(rec[k]) for k in ("family","method","cohort")]==identity["context"]]
            replay=None
            if same and not p["material_novelty"]:
                rec=sorted(same,key=lambda r:r["research_id"])[0]
                replay={"research_id":rec["research_id"],"replay_key":research_replay_key(m,rec["research_id"])}
            unknowns=sorted(k for k,v0 in p["critics"].items() if v0 is None)
            concerns=sorted(k for k,v0 in p["critics"].items() if v0 is False)
            # Priority is advisory ordinal, not learned scientific decision.
            uncertainty=int(bool(unknowns or concerns)); transfer=int(rule=="transfer")
            rank=rank_research_proposals(m,[{"proposal_id":hid,"family":p["family"],"method":meth,
                   "cohort":p["cohort"],"novelty":p["novelty_reason"],"material_novelty":p["material_novelty"],
                   "replay_of":replay,"decision":decision,"cheap_test":null,
                   "information":2 if uncertainty else 1,"transfer":2 if transfer else 1,
                   "cost":min(3,p["cost_units"]-1)}])["proposals"][0]
            duplicate=rank["status"]=="DUPLICATE_REVIEW_EXISTING"
            status=("REVIEW_DUPLICATE" if duplicate else "CRITIC_REVIEW" if concerns or unknowns
                    or bool(same) or not p["material_novelty"] else "NEW_ADVISORY")
            components={"existing_memory_rank":rank["advisory_score"],"novelty":int(p["material_novelty"]),
                        "decision_value":1,"uncertainty":uncertainty,"transfer":transfer,"cost_units":p["cost_units"]}
            score=components["existing_memory_rank"]+components["novelty"]+1+uncertainty+transfer-min(3,p["cost_units"]-1)
            edge(feat,"MOTIVATES_HYPOTHESIS",hid);edge(obs,"MOTIVATES_HYPOTHESIS",hid);edge(hid,"CONCERNS_MODEL",model)
            for match in rank["matches"]:
                for rid in match["receipt_ids"]:
                    receipt=next(r for r in m["receipts"] if r["id"]==rid)
                    prior=node("MEMORY_RECEIPT",{"receipt_id":rid,"body_sha256":receipt["body_sha256"]})
                    edge(prior,"PRIOR_REFERENCE_NOT_CAUSAL_PROOF",hid)
            hypotheses.append({"hypothesis_id":hid,"rule":rule,"observed_metric":metric,"observed_value":v,
                   "status":status,"duplicate_replay":replay,"unknown_critic_flags":unknowns,
                   "adverse_critic_flags":concerns,"prior_references":rank["matches"],
                   "priority_components":components,"priority_score":score,"model_or_gate_changed":False,
                   "execution_authorized":False})
    body={"version":VERSION,"memory_sha256":m["memory_sha256"],
          "observation_sha256s":sorted(expected_observation_sha256s),
          "nodes":sorted(nodes.values(),key=lambda n:n["id"]),
          "edges":[{"from":a,"relation":r,"to":b} for a,r,b in sorted(edges)],
          "hypotheses":sorted(hypotheses,key=lambda h:(-h["priority_score"],h["hypothesis_id"])),
          "scope":"READ_ONLY_ADVISORY_CALLER_PINNED_NOT_ATTESTED","formal_gates_advanced":False}
    return {**body,"graph_sha256":fingerprint(body)}


def formula_review(report, *, expected_report_sha256):
    """Preserve applicability and counterevidence; never pick/change live formula."""
    fields={"formula_sha256","domain","regime","sample_count","state_available_before_outcome",
            "state_uncertainty","drift_observed","consecutive_adverse_batches","paired_delta","evidence_sha256",
            "counterevidence_sha256s","sensitivity","scope"}
    if type(report) is not dict or set(report)!=fields or fingerprint(report)!=_digest(expected_report_sha256):
        raise ValueError("unexpected or unpinned formula report")
    for k in ("formula_sha256","evidence_sha256"):_digest(report[k])
    for k in ("domain","regime","sensitivity"):_text(report[k])
    if report["scope"] not in ("SYNTHETIC_OFFLINE","DEVELOPMENT_DIAGNOSTIC","HISTORICAL_REFERENCE"):
        raise ValueError("unsupported formula scope")
    _int(report["sample_count"],0,10**8);_int(report["consecutive_adverse_batches"],0,10**5)
    for k in ("state_available_before_outcome","drift_observed"):
        if report[k] is not None and type(report[k]) is not bool:raise ValueError("invalid flag")
    if report["state_uncertainty"] not in ("KNOWN","UNCERTAIN","UNKNOWN"):raise ValueError("invalid state uncertainty")
    if report["paired_delta"] is not None:_number(report["paired_delta"])
    if report["sample_count"]==0 and report["paired_delta"] is not None:raise ValueError("loss without samples")
    if type(report["counterevidence_sha256s"]) is not list or len(report["counterevidence_sha256s"])>64:
        raise ValueError("invalid counterevidence")
    for k in report["counterevidence_sha256s"]:_digest(k)
    reasons=[]
    if report["sample_count"]==0 or report["paired_delta"] is None:reasons.append("MISSING_EVIDENCE")
    if report["state_available_before_outcome"] is not True:reasons.append("PRE_OUTCOME_STATE_UNVERIFIED")
    if report["state_uncertainty"]!="KNOWN":reasons.append("STATE_UNCERTAINTY")
    if report["drift_observed"] is not False:reasons.append("DRIFT_OR_UNKNOWN")
    if report["consecutive_adverse_batches"]>0 or (report["paired_delta"] is not None and report["paired_delta"]>0):
        reasons.append("ADVERSE_OR_PERSISTENT_LOSS")
    if not report["counterevidence_sha256s"]:reasons.append("COUNTEREVIDENCE_MISSING")
    output={"report":parse_json(canonical_json(report)),"report_sha256":expected_report_sha256,
            "review_reasons":reasons,"disposition":"REVIEW_REQUIRED" if reasons else "RETAIN_BASELINE_PENDING_EVIDENCE",
            "scope":"ADVISORY_ONLY_CALLER_PINNED_NOT_ATTESTED","default_changed":False,"formal_gates_advanced":False}
    return {**output,"review_sha256":fingerprint(output)}

