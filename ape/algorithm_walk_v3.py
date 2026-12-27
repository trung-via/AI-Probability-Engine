"""V3 historical-only comparison, reusing V2 temporal and score contracts."""
from .core import fingerprint, code_fingerprint, canonical_json, parse_json
from .forecast_contract import fields, identifier, seal_prediction, verify_prediction
from .model_registry import BASELINE, CandidateUnavailable, primary_metric
from .walk_forward import (config as v2_config, dataset, walk_forward_folds, _key, _admit,
                           _visible, _verify_source, _verify_model, _loss, summarize_pairs,
                           MAX_PREDICTIONS, synthetic_fixture)
from .validation import _utc
from .algorithm_candidates_v3 import CANDIDATES, V3_CANDIDATES, VERSION as MODEL_VERSION, options, fit_v3

VERSION = "APE.HistoricalAlgorithmV3.v1"


def configuration(value):
    if type(value) is not dict or "candidates" not in value:
        raise ValueError("invalid V3 config")
    roster=value["candidates"]
    if (type(roster) is not list or not 1<=len(roster)<=len(CANDIDATES)
            or any(type(n) is not str or n not in CANDIDATES for n in roster)
            or len(set(roster))!=len(roster)):
        raise ValueError("invalid V3 candidate roster")
    return {**v2_config({**value,"candidates":["recent"]}),"candidates":list(roster)}


def _fit(name, source, opt, c):
    try:
        return fit_v3(name,source,opt,c),None,0
    except CandidateUnavailable as e:
        return None,e.reason,e.attempts
    except (ArithmeticError,RuntimeError):
        return None,"NATIVE_NUMERICAL_FAILURE",1


def _wrapper(name, fit, reason, attempts, baseline, source, protocol_sha, code_sha):
    actual=fit or baseline
    state="PREDICT" if fit else "BASELINE" if baseline else "ABSTAIN"
    if actual is None:
        model={"candidate_id":name,"version":MODEL_VERSION,"failure_reason":reason,"fit_attempt_count":attempts}
        digest=fingerprint(model);dist=None
    else:
        model=actual["model"];digest=actual["model_sha256"];dist=actual["distribution"]
    current=source["target"]
    available=max((r["available_at"] for r in source["train"]+source["development"]),default=current["origin"])
    p=seal_prediction({"target":current,"candidate_id":name,"baseline_id":BASELINE,
                       "model_id":model["candidate_id"],"model_version":model["version"],
                       "model_sha256":digest,"source_sha256":fingerprint(source),
                       "protocol_sha256":protocol_sha,"code_sha256":code_sha,"available_at":available,
                       "distribution":dist,"state":state,"reason":None if fit else reason,
                       "uncertainty":"Historical predictive representation only; not parameter confidence or live evidence",
                       "evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False})
    w={"prediction":p,"actual_model":model,"attempted_fit_count":model["fit_attempt_count"] if fit else attempts,
       "failure_reason":None if fit else reason}
    _verify_model(w,verify_prediction(p),source)
    return w


def run(payload):
    fields(payload,("config","provenance","targets","observations","reconciled_at","algorithm_options"))
    c=configuration(payload["config"]);opt=options(payload["algorithm_options"])
    provenance=payload["provenance"]
    fields(provenance,("source_url","license","timezone","availability_basis"))
    provenance={k:identifier(v) for k,v in provenance.items()}
    targets,revisions=dataset(payload["targets"],payload["observations"])
    # Reject incoherent registered domain rather than silently use it.
    for t in targets:
        d=t["target_definition"];s=t["spec"]
        if d in opt["composition_rules"] and (s["kind"]!="multiclass" or
                set(s["classes"])!=set(opt["composition_rules"][d]["classes"])):
            raise ValueError("composition declaration contradicts target support")
        if d in opt["fixed_trial_definitions"]+opt["bounded_count_definitions"] and s["kind"]!="count":
            raise ValueError("count-domain declaration contradicts target shape")
    protocol={"version":VERSION,"config":c,"algorithm_options":opt,"provenance":provenance,
              "evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
              "score_contract":"V2 same representation proper score; no cross-kind pooling"}
    ph=fingerprint(protocol);code=code_fingerprint();issued=[]
    for fold in walk_forward_folds(targets,c):
        for t in fold["test"]:
            if (len(issued)+1)*(1+len(c["candidates"]))>MAX_PREDICTIONS:
                raise ValueError("V3 prediction capacity exceeded")
            source={"target":t,"provenance":provenance,"train":[],"development":[],"excluded":[],
                    "raw_boundary":{"development_start":fold["development_start"],"origin":fold["origin"]}}
            for part,edge in (("train",fold["development_start"]),("development",fold["origin"])):
                for old in fold[part]:
                    if _key(old)!=_key(t):continue
                    row,error=_admit(old,revisions,edge)
                    if row is not None:source[part].append(row)
                    else:source["excluded"].append({"target_id":old["target_id"],"partition":part,"reason":error})
            _verify_source(source,revisions,verify_fit_catalog=True)
            base,reason,attempts=_fit(BASELINE,source,opt,c)
            wrappers=[_wrapper(BASELINE,base,reason,attempts,None,source,ph,code)]
            for name in c["candidates"]:
                fit,reason,attempts=_fit(name,source,opt,c)
                wrappers.append(_wrapper(name,fit,reason,attempts,base,source,ph,code))
            body={"source":source,"source_sha256":fingerprint(source),"forecasts":wrappers}
            issued.append({**body,"issuance_sha256":fingerprint(body)})
    # Outcome access only after all fit state is committed.
    pairs=[];cut=_utc(payload["reconciled_at"])
    for i in issued:
        t=i["source"]["target"];forecasts=[w["prediction"] for w in i["forecasts"]]
        base=forecasts[0]
        rev=_visible(revisions,t,cut,inclusive=True) if cut>=t["target_end"] else None
        y=rev["label"] if rev else None
        b,be=_loss(base,y)
        for p in forecasts[1:]:
            a,ae=_loss(p,y);paired=a is not None and b is not None
            pairs.append({"target_id":t["target_id"],"series_id":t["series_id"],"target_definition":t["target_definition"],
                          "origin":t["origin"],"target_end":t["target_end"],"horizon_seconds":t["horizon_seconds"],
                          "representation":t["spec"]["kind"],"shape_sha256":fingerprint(t["spec"]),
                          "metric":primary_metric(t["spec"]),"candidate_id":p["candidate_id"],"baseline_id":BASELINE,
                          "candidate_state":p["state"],"candidate_reason":p["reason"],"baseline_state":base["state"],
                          "outcome_status":"RESOLVED" if y is not None else "UNKNOWN","outcome":y,
                          "revision_id":rev["revision_id"] if rev else None,"label_available_at":rev["available_at"] if rev else None,
                          "candidate_loss":a if paired else None,"baseline_loss":b if paired else None,
                          "paired":paired,"loss_error":ae or be})
    body={"version":VERSION,"evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
          "protocol":protocol,"protocol_sha256":ph,"snapshot_sha256":fingerprint({"targets":targets,
            "observations":[r for tid in sorted(revisions) for r in revisions[tid]]}),
          "reconciled_at":cut,"issuances":issued,"paired_rows":pairs,"comparison_groups":summarize_pairs(pairs,c["candidates"]),
          "target_count":len(targets),"issued_target_count":len(issued),
          "skipped_target_ids":sorted({t["target_id"] for t in targets}-{i["source"]["target"]["target_id"] for i in issued}),
          "limitations":"Offline declared chronology, no independent timestamp/holdout, no automatic selection or formal gate."}
    return {**parse_json(canonical_json(body)),"run_sha256":fingerprint(body)}


def demo_fixture():
    x=synthetic_fixture();x["config"]["candidates"]=list(CANDIDATES)
    # Existing fixture count remains a bounded count. Add distinct fixed-trial
    # and composition cases with complete exact target supports.
    count_rows=[t for t in x["targets"] if t["series_id"]=="count"]
    count_obs={r["target_id"]:r for r in x["observations"]}
    classes={"0,3":[0,3],"1,2":[1,2],"2,1":[2,1],"3,0":[3,0]}
    for j,t in enumerate(count_rows):
        for name,spec,label in (("trial",{"kind":"count","max_count":4},[0,4,0,4,1,3][j%6]),
                                ("composition",{"kind":"multiclass","classes":list(classes)},list(classes)[j%4]),
                                ("overdispersed",{"kind":"count","max_count":12},[0,0,12,0,9,0][j%6])):
            tid=name+"-"+t["target_id"];definition="Synthetic "+name
            x["targets"].append({**t,"target_id":tid,"series_id":name,"target_definition":definition,"spec":spec})
            if t["target_id"] in count_obs:
                x["observations"].append({**count_obs[t["target_id"]],"target_id":tid,"label":label})
    x["algorithm_options"]={"period_seconds":5*86400,"decay":.8,"beta_concentration":4.,
         "fixed_trial_definitions":["Synthetic trial"],
         "bounded_count_definitions":["Synthetic deterministic count outcome","Synthetic overdispersed"],
         "composition_rules":{"Synthetic composition":{"components":["a","b"],"trials":3,"classes":classes}}}
    return x
