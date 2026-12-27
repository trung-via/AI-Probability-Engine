"""P156-159 pre-outcome train-only transparent routing, exploratory V3 opt-in."""
from collections import Counter, defaultdict
from datetime import timedelta
from math import fsum, isfinite
from statistics import median
from hashlib import sha256
from .core import fingerprint, timestamp, canonical_json, parse_json
from .forecast_contract import fields, identifier, digest, verify_prediction
from .validation import _utc
from .walk_forward import dataset, walk_forward_folds, _key, _admit, _verify_source, _verify_model, _visible, _loss, summarize_pairs
from .algorithm_walk_v3 import configuration, run, VERSION as WALK_VERSION
from .algorithm_candidates_v3 import options, MAX_ROWS
from .algorithm_registry_v3 import inventory
from .model_registry import BASELINE, primary_metric
from .source_registry_v1 import verify_source

VERSION="APE.TrainOnlyRouting.v1"
RULE={"minimum_train":8,"recent_drift_scaled":0.25,"seasonal_min_pairs":3,
      "seasonal_ratio":0.75,"high_zero_rate":0.5,"rare_event_rate":0.1}

def _numeric(values):
    if not values:return None
    scale=max(abs(float(v)) for v in values)
    norm=[float(v)/scale if scale else 0. for v in values]
    mu=fsum(norm)/len(norm)
    variance=fsum((v-mu)**2 for v in norm)/len(norm)
    # Safe representation even for extreme finite target values.
    mid=len(norm)//2
    drift=abs(fsum(norm[mid:])/len(norm[mid:])-fsum(norm[:mid])/mid) if mid else None
    return {"min":min(values),"max":max(values),"median":median(norm)*scale,
            "scale":scale,"mean":mu*scale,"variance_scaled":variance,
            "half_shift_scaled":drift,"constant":all(v==values[0] for v in values)}

def _profile(current, train, excluded, period_seconds):
    labels=[r["label"] for r in train];n=len(labels)
    shape=current["spec"];kind=shape["kind"]
    by_time={timestamp(r["target"]["origin"]):r["label"] for r in train}
    now=timestamp(current["origin"]);period=timedelta(seconds=period_seconds)
    times=sorted(by_time)
    lag_pairs=[(by_time[t-period],by_time[t]) for t in times if t-period in by_time]
    phase_count=sum((now-t)%period==timedelta(0) for t in times)
    numeric=_numeric(labels) if kind in ("binary","count","quantile") else None
    seasonal_ratio=None
    if numeric and lag_pairs and n>1 and numeric["scale"]>0:
        scale=numeric["scale"]
        lag=fsum(abs(x/scale-y/scale) for x,y in lag_pairs)/len(lag_pairs)
        adjacent=fsum(abs(by_time[a]/scale-by_time[b]/scale) for a,b in zip(times,times[1:]))/(n-1)
        if adjacent>0:seasonal_ratio=lag/adjacent
        if seasonal_ratio is not None and not isfinite(seasonal_ratio):seasonal_ratio=None
    delay=[(timestamp(r["available_at"])-timestamp(r["target"]["target_end"])).total_seconds() for r in train]
    counts=None
    if kind in ("binary","count","multiclass"):
        observed=Counter(labels);counts=[{"value":k,"count":v} for k,v in sorted(observed.items())]
    binary_rate=sum(labels)/n if n and kind=="binary" else None
    zero_rate=labels.count(0)/n if n and kind in ("binary","count") else None
    return {"kind":kind,"raw_train_targets":n+len(excluded),"admitted_train":n,
      "excluded_reason_counts":dict(sorted(Counter(r["reason"] for r in excluded).items())),
      "missing_or_delayed_count":sum(r["reason"]=="LABEL_UNKNOWN_OR_NOT_RELEASED" for r in excluded),
      "missing_vs_unreleased":"NOT_IDENTIFIED_SEPARATELY_AT_CUTOFF",
      "median_release_delay_seconds":median(delay) if delay else None,
      "max_release_delay_seconds":max(delay) if delay else None,
      "label_counts":counts,"numeric":numeric,
      "component_numeric":{c:_numeric([v[i] for v in labels]) for i,c in enumerate(shape["components"])} if kind in ("joint_empirical","marginal_quantiles") else None,
      "zero_rate":zero_rate,"binary_event_rate":binary_rate,
      "rare_binary_event":(min(binary_rate,1-binary_rate)<=RULE["rare_event_rate"]) if binary_rate is not None else None,
      "seasonal":{"period_seconds":period_seconds,"phase_matches":phase_count,"exact_lag_pairs":len(lag_pairs),
                  "exact_current_lag_available":now-period in by_time,"lag_vs_adjacent_absdiff_ratio":seasonal_ratio,
                  "interpretation":"descriptive admitted data, not validated seasonality"},
      "chronology":"STRICT_TRAIN_BEFORE_DEVELOPMENT_START"}

def _compatible(name, t, p, opt, c, kind_by_model):
    n=p["admitted_train"];k=t["spec"]["kind"];d=t["target_definition"]
    if k not in kind_by_model[name]:return "UNSUPPORTED_TARGET_KIND"
    if not n:return "NO_ADMITTED_TRAIN_LABEL"
    if n>MAX_ROWS:return "TRAIN_BUDGET_EXCEEDED"
    if name=="development_recent":return "REQUIRES_DEVELOPMENT_FIT_EXCLUDED_FROM_TRAIN_ONLY_ROUTER"
    if name=="binary_logistic_trend" and p["numeric"]["constant"]:return "CONSTANT_BINARY_TRAIN"
    if name=="beta_binomial" and d not in opt["fixed_trial_definitions"]:return "REQUIRES_DECLARED_FIXED_TRIAL_COUNT"
    if name=="dirichlet_multinomial" and (d not in opt["composition_rules"] or set(t["spec"]["classes"])!=set(opt["composition_rules"][d]["classes"])):return "REQUIRES_COMPLETE_DECLARED_COMPOSITION_SUPPORT"
    if name in ("poisson_bounded","nb_bounded","hurdle_poisson_bounded","count_mixture") and d not in opt["bounded_count_definitions"]:return "REQUIRES_DECLARED_BOUNDED_COUNT"
    if name=="hurdle_poisson_bounded" and p["zero_rate"]==1:return "NO_POSITIVE_TRAIN_LABEL"
    if name=="nb_bounded":
        num=p["numeric"]
        if n<2 or not num["scale"] or num["mean"]<=0 or num["scale"]*num["variance_scaled"]*n/(n-1) <= num["mean"]/num["scale"]:
            return "NO_TRAIN_OVERDISPERSION"
    if name=="gaussian_quantiles" and n<2:return "INSUFFICIENT_VARIANCE_SAMPLE"
    if name=="seasonal_empirical" and not p["seasonal"]["phase_matches"]:return "NO_ADMITTED_SEASONAL_PHASE_MATCH"
    if name=="seasonal_naive_quantile" and not (p["seasonal"]["exact_current_lag_available"] and p["seasonal"]["exact_lag_pairs"]):return "NO_ADMITTED_EXACT_SEASONAL_LAG_OR_RESIDUAL_PAIR"
    return "COMPATIBLE_PRE_FIT_NOT_FIT_SUCCESS"

def _select(t,p,compat):
    eligible={v["candidate_id"] for v in compat if v["status"]=="COMPATIBLE_PRE_FIT_NOT_FIT_SUCCESS"}
    def first(names,why):
        for name in names:
            if name in eligible:return name,why
        return BASELINE if BASELINE in eligible else None,"EMPIRICAL_FALLBACK_OR_ABSTAIN"
    if BASELINE not in eligible:return None,"NO_ELIGIBLE_EMPIRICAL"
    if p["admitted_train"]<RULE["minimum_train"]:return BASELINE,"SMALL_TRAIN_EMPIRICAL"
    k=t["spec"]["kind"];s=p["seasonal"];num=p["numeric"]
    if s["exact_lag_pairs"]>=RULE["seasonal_min_pairs"] and s["lag_vs_adjacent_absdiff_ratio"] is not None and s["lag_vs_adjacent_absdiff_ratio"]<=RULE["seasonal_ratio"]:
        return first(["seasonal_naive_quantile","seasonal_empirical"],"DESCRIPTIVE_EXACT_LAG_SIGNAL")
    if num and num["half_shift_scaled"] is not None and num["half_shift_scaled"]>=RULE["recent_drift_scaled"]:
        return first(["exponential_smoothing","recent"],"DESCRIPTIVE_HALF_SHIFT")
    if k=="count":
        if "beta_binomial" in eligible:return "beta_binomial","DECLARED_FIXED_TRIALS"
        if p["zero_rate"] is not None and p["zero_rate"]>=RULE["high_zero_rate"] and "hurdle_poisson_bounded" in eligible:return "hurdle_poisson_bounded","HIGH_ZERO_RATE_HEURISTIC_NOT_STRUCTURAL_ZERO"
        return first(["nb_bounded","poisson_bounded","count_mixture"],"DECLARED_BOUNDED_COUNT_HEURISTIC")
    if k=="multiclass" and "dirichlet_multinomial" in eligible:return "dirichlet_multinomial","DECLARED_FIXED_COMPOSITION"
    return BASELINE,"NO_PREDECLARED_RULE_TRIGGERED"

def _setup(payload, source_record):
    fields(payload,("config","provenance","targets","observations","reconciled_at","algorithm_options"))
    r=verify_source(source_record);prov=payload["provenance"]
    if r["availability_verification"]=="UNKNOWN":
        raise ValueError("routing requires explicit declared release basis; no inferred available_at")
    fields(prov,("source_url","license","timezone","availability_basis"))
    expected={"source_url":r["source_url"],"license":r["license"],"timezone":r["semantics"]["timezone"],"availability_basis":r["semantics"]["availability_basis"]}
    if prov!=expected:raise ValueError("V3 provenance differs from source registry")
    c=configuration(payload["config"]);opt=options(payload["algorithm_options"])
    targets,_=dataset(payload["targets"],[])
    for t in targets:
        definition=t["target_definition"];shape=t["spec"]
        if definition in opt["composition_rules"] and (shape["kind"]!="multiclass" or set(shape["classes"])!=set(opt["composition_rules"][definition]["classes"])):
            raise ValueError("composition declaration contradicts target support")
        if definition in opt["fixed_trial_definitions"]+opt["bounded_count_definitions"] and shape["kind"]!="count":
            raise ValueError("count-domain declaration contradicts target shape")
    # Do not canonicalize or read held labels; only index target id references.
    if type(payload["observations"]) is not list:raise ValueError("observation list required")
    from .walk_forward import MAX_OBSERVATIONS
    if len(payload["observations"])>MAX_OBSERVATIONS:raise ValueError("bounded observations required")
    indexed=defaultdict(list)
    for obs in payload["observations"]:
        if type(obs) is not dict or type(obs.get("target_id")) is not str:raise ValueError("invalid observation target identity")
        indexed[obs["target_id"]].append(obs)
    return r,c,opt,targets,indexed

def _decision(r,c,opt,current,fold,indexed):
    # Only same logical series/horizon/shape raw train rows; future revisions
    # are excluded by release metadata before labels are accessed.
    raw=[t for t in fold["train"] if _key(t)==_key(current)]
    edge=fold["development_start"]
    available=[]
    for t in raw:
        for obs in indexed.get(t["target_id"],()):
            if obs.get("available_at") is not None and _utc(obs["available_at"])<edge:
                available.append(obs)
    train=[];excluded=[]
    if raw:
        canonical,revisions=dataset(raw,available)
        for t in canonical:
            row,reason=_admit(t,revisions,edge)
            if row is not None:train.append(row)
            else:excluded.append({"target_id":t["target_id"],"reason":reason})
    p=_profile(current,train,excluded,opt["period_seconds"])
    kind_by_model={e["id"]:e["target_kinds"] for e in inventory()["entries"] if e["id"] in (BASELINE,*c["candidates"])}
    compatibility=[{"candidate_id":name,"status":_compatible(name,current,p,opt,c,kind_by_model)} for name in (BASELINE,*c["candidates"])]
    selected,reason=_select(current,p,compatibility)
    body={"version":VERSION,"method":"TRANSPARENT_RULE_V1","meta_learning":"NOT_ESTABLISHED",
          "evidence_lane":"RETROSPECTIVE_ONLY","independent_preoutcome_timestamp":False,
          "source_semantic_sha256":r["semantic_sha256"],"target":current,
          "train_cutoff":edge,"decision_origin":current["origin"],"train_sha256":fingerprint({"raw_targets":raw,"admitted":train,"excluded":excluded}),
          "admitted_train_sha256":fingerprint(train),"config_sha256":fingerprint(c),"options_sha256":fingerprint(opt),"rule_sha256":fingerprint(RULE),
          "profile":p,"compatibility":compatibility,"selected_candidate":selected,"selection_reason":reason,
          "selection_state":"SELECTED_PRE_FIT" if selected else "ABSTAIN","fit_success":None,
          "expected_loss":None,"expected_loss_uncertainty":None,"formal_gate_advanced":False}
    return {**body,"decision_sha256":fingerprint(body)}

def route(payload, target_id, source_record):
    target_id=identifier(target_id);r,c,opt,targets,indexed=_setup(payload,source_record)
    for fold in walk_forward_folds(targets,c):
        for t in fold["test"]:
            if t["target_id"]==target_id:return _decision(r,c,opt,t,fold,indexed)
    raise ValueError("target is not a scheduled V3 origin")

def route_all(payload, source_record):
    r,c,opt,targets,indexed=_setup(payload,source_record)
    return [_decision(r,c,opt,t,fold,indexed) for fold in walk_forward_folds(targets,c) for t in fold["test"]]

def evaluate_routing(payload,source_record,fixed_candidate):
    """Compare frozen routing decisions to native V3 report on identical outcomes.

    Full V3 benchmark runs all declared candidates; this is not a compute-saving
    executor. Outcomes accessed by incumbent after all route decisions exist.
    """
    if fixed_candidate not in payload["config"]["candidates"]:raise ValueError("fixed comparator must be declared")
    decisions=route_all(payload,source_record)
    report=run(payload)
    raw=canonical_json(report).encode("utf-8")
    return compare_routing(decisions,raw,source_record,fixed_candidate,
                           frozen_payload=payload,expected_decisions_sha256=fingerprint(decisions),
                           expected_report_sha256=sha256(raw).hexdigest())

def _verify_native_report(report,payload,reg):
    """Reconcile exact original catalog/digests/forecasts/paired score rows, no fit."""
    fields(report,("version","evidence_lane","formal_gate_advanced","protocol","protocol_sha256","snapshot_sha256",
                   "reconciled_at","issuances","paired_rows","comparison_groups","target_count","issued_target_count",
                   "skipped_target_ids","limitations","run_sha256"))
    if report["version"]!=WALK_VERSION or report["evidence_lane"]!="HISTORICAL_ONLY" or report["formal_gate_advanced"] is not False:
        raise ValueError("unsupported native report lane")
    if report["run_sha256"]!=fingerprint({k:v for k,v in report.items() if k!="run_sha256"}):
        raise ValueError("V3 report digest mismatch")
    reg,c,opt,targets,_=_setup(payload,reg)
    targets,revisions=dataset(payload["targets"],payload["observations"])
    protocol={"version":WALK_VERSION,"config":c,"algorithm_options":opt,"provenance":payload["provenance"],
              "evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
              "score_contract":"V2 same representation proper score; no cross-kind pooling"}
    if canonical_json(report["protocol"])!=canonical_json(protocol) or report["protocol_sha256"]!=fingerprint(protocol):
        raise ValueError("V3 protocol differs from frozen payload")
    snapshot={"targets":targets,"observations":[r for tid in sorted(revisions) for r in revisions[tid]]}
    cutoff=_utc(payload["reconciled_at"])
    if report["snapshot_sha256"]!=fingerprint(snapshot) or report["reconciled_at"]!=cutoff:
        raise ValueError("V3 snapshot/reconciliation differs from frozen payload")
    expected_sources={}
    for fold in walk_forward_folds(targets,c):
        for t in fold["test"]:
            source={"target":t,"provenance":payload["provenance"],"train":[],"development":[],"excluded":[],
                    "raw_boundary":{"development_start":fold["development_start"],"origin":fold["origin"]}}
            for part,edge in (("train",fold["development_start"]),("development",fold["origin"])):
                for old in fold[part]:
                    if _key(old)!=_key(t):continue
                    row,error=_admit(old,revisions,edge)
                    if row is not None:source[part].append(row)
                    else:source["excluded"].append({"target_id":old["target_id"],"partition":part,"reason":error})
            expected_sources[t["target_id"]]=source
    if (type(report["target_count"]) is not int or report["target_count"]!=len(targets)
            or type(report["issued_target_count"]) is not int or report["issued_target_count"]!=len(expected_sources)
            or report["skipped_target_ids"]!=sorted({t["target_id"] for t in targets}-set(expected_sources))):
        raise ValueError("V3 target roster differs from frozen payload")
    if type(report["issuances"]) is not list or type(report["paired_rows"]) is not list:
        raise ValueError("native report collections required")
    issued={};paired={};expected_pairs=[];code=None
    for issuance in report["issuances"]:
        fields(issuance,("source","source_sha256","forecasts","issuance_sha256"))
        source=issuance["source"];t=source["target"];tid=t["target_id"]
        if tid in issued or tid not in expected_sources or canonical_json(source)!=canonical_json(expected_sources[tid]):
            raise ValueError("native source differs from frozen fitted roster")
        if issuance["source_sha256"]!=fingerprint(source) or issuance["issuance_sha256"]!=fingerprint({k:v for k,v in issuance.items() if k!="issuance_sha256"}):
            raise ValueError("native issuance digest mismatch")
        available=_verify_source(source,revisions,verify_fit_catalog=True)
        forecasts={}
        if type(issuance["forecasts"]) is not list:raise ValueError("native forecasts must be list")
        for wrapper in issuance["forecasts"]:
            fields(wrapper,("prediction","actual_model","attempted_fit_count","failure_reason"))
            pred=verify_prediction(wrapper["prediction"]);name=pred["candidate_id"]
            if name in forecasts or pred["target"]!=t or pred["source_sha256"]!=issuance["source_sha256"] or pred["available_at"]!=available or pred["protocol_sha256"]!=report["protocol_sha256"] or pred["baseline_id"]!=BASELINE:
                raise ValueError("native prediction identity/source/protocol mismatch")
            if code is None:code=pred["code_sha256"]
            if pred["code_sha256"]!=code:raise ValueError("native code identity mismatch")
            _verify_model(wrapper,pred,source)
            forecasts[name]=(pred,wrapper)
        if set(forecasts)!={BASELINE,*c["candidates"]}:raise ValueError("native candidate roster mismatch")
        base,bw=forecasts[BASELINE]
        if base["state"]=="BASELINE":raise ValueError("native baseline fallback forbidden")
        revision=_visible(revisions,t,cutoff,inclusive=True) if cutoff>=t["target_end"] else None
        y=revision["label"] if revision else None
        b,be=_loss(base,y)
        for name in c["candidates"]:
            pred,wrapper=forecasts[name]
            if pred["state"]=="BASELINE" and (canonical_json(pred["distribution"])!=canonical_json(base["distribution"]) or canonical_json(wrapper["actual_model"])!=canonical_json(bw["actual_model"])):
                raise ValueError("native fallback differs from exact baseline")
            a,ae=_loss(pred,y);common=a is not None and b is not None
            row={"target_id":tid,"series_id":t["series_id"],"target_definition":t["target_definition"],
                 "origin":t["origin"],"target_end":t["target_end"],"horizon_seconds":t["horizon_seconds"],
                 "representation":t["spec"]["kind"],"shape_sha256":fingerprint(t["spec"]),"metric":primary_metric(t["spec"]),
                 "candidate_id":name,"baseline_id":BASELINE,"candidate_state":pred["state"],"candidate_reason":pred["reason"],
                 "baseline_state":base["state"],"outcome_status":"RESOLVED" if y is not None else "UNKNOWN",
                 "outcome":y,"revision_id":revision["revision_id"] if revision else None,
                 "label_available_at":revision["available_at"] if revision else None,"candidate_loss":a if common else None,
                 "baseline_loss":b if common else None,"paired":common,"loss_error":ae or be}
            expected_pairs.append(row);paired[tid,name]=row
        issued[tid]=issuance
    if set(issued)!=set(expected_sources):raise ValueError("native issuance roster incomplete")
    if canonical_json(report["paired_rows"])!=canonical_json(expected_pairs):
        raise ValueError("native paired row identity, state, outcome or score mismatch")
    if canonical_json(report["comparison_groups"])!=canonical_json(summarize_pairs(expected_pairs,c["candidates"])):
        raise ValueError("native group summary mismatch")
    return protocol,issued,paired

def compare_routing(decisions,report_bytes,source_record,fixed_candidate,*,frozen_payload,
                    expected_decisions_sha256,expected_report_sha256):
    """Require original bytes pin and frozen catalog; reconcile without refitting.

    Pins are caller-provided, not external timestamp or signature authentication.
    """
    r=verify_source(source_record)
    digest(expected_decisions_sha256);digest(expected_report_sha256)
    if type(report_bytes) is not bytes or sha256(report_bytes).hexdigest()!=expected_report_sha256:
        raise ValueError("V3 original report bytes pin mismatch")
    if type(decisions) is not list or fingerprint(decisions)!=expected_decisions_sha256:
        raise ValueError("original routing decision-set pin mismatch")
    # Strict exact canonical equality enforces every constant, field/type, raw
    # train hash, compatibility and selection against the actual frozen catalog.
    expected=route_all(frozen_payload,r)
    if canonical_json(decisions)!=canonical_json(expected):
        raise ValueError("routing decision differs from frozen payload/rule")
    report=parse_json(report_bytes.decode("utf-8"))
    protocol,issued,paired=_verify_native_report(report,frozen_payload,r)
    if fixed_candidate not in protocol["config"]["candidates"]:
        raise ValueError("fixed comparator must be declared")
    decision_idx={d["target"]["target_id"]:d for d in decisions}
    if len(decision_idx)!=len(decisions) or set(decision_idx)!=set(issued):
        raise ValueError("routing and V3 origins mismatch")
    comparisons=[]
    for t,d in decision_idx.items():
        fixed=paired[t,fixed_candidate]
        chosen=d["selected_candidate"]
        row=paired[t,chosen] if chosen not in (BASELINE,None) else None
        select_loss=(row["candidate_loss"] if row else fixed["baseline_loss"] if chosen==BASELINE else None)
        state=(row["candidate_state"] if row else fixed["baseline_state"] if chosen==BASELINE else "ABSTAIN")
        losses=[select_loss,fixed["baseline_loss"],fixed["candidate_loss"]]
        comparisons.append({"target_id":t,"decision_sha256":d["decision_sha256"],
          "shape_sha256":fixed["shape_sha256"],"metric":fixed["metric"],"series_id":fixed["series_id"],
          "target_definition":fixed["target_definition"],"horizon_seconds":fixed["horizon_seconds"],
          "selected_candidate":chosen,"routing_actual_state":state,"routing_loss":losses[0],
          "baseline_loss":losses[1],"fixed_loss":losses[2],"fixed_candidate":fixed_candidate,
          "outcome_status":fixed["outcome_status"],"all_three_paired":all(v is not None for v in losses)})
    # Avoid heterogeneous score pooling; preserve per-representation/series.
    groups=defaultdict(list)
    for row in comparisons:groups[(row["series_id"],row["target_definition"],row["horizon_seconds"],row["shape_sha256"],row["metric"])].append(row)
    summaries=[]
    for key,rows in sorted(groups.items()):
        common=[x for x in rows if x["all_three_paired"]]
        summaries.append({"group":list(key),"requested":len(rows),"common_paired":len(common),
            "unknown_outcomes":sum(x["outcome_status"]=="UNKNOWN" for x in rows),
            "routing_states":dict(sorted(Counter(x["routing_actual_state"] for x in rows).items())),
            "routing_vs_baseline_mean_delta":fsum(x["routing_loss"]-x["baseline_loss"] for x in common)/len(common) if common else None,
            "routing_vs_fixed_mean_delta":fsum(x["routing_loss"]-x["fixed_loss"] for x in common)/len(common) if common else None,
            "routing_adverse_vs_baseline":sum(x["routing_loss"]>x["baseline_loss"] for x in common)})
    body={"version":"APE.RoutingComparison.v1","source_record_sha256":source_record["record_sha256"],
          "v3_run_sha256":report["run_sha256"],"original_report_bytes_sha256":expected_report_sha256,"original_decisions_sha256":expected_decisions_sha256,"decisions":decisions,"comparisons":comparisons,"groups":summaries,
          "meta_learning":"NOT_ESTABLISHED","evidence_lane":"RETROSPECTIVE_ONLY",
          "formal_gate_advanced":False,"limitations":"Same-source rule benchmark; no external-source learned selector, no independent prospective timestamp."}
    return {**body,"comparison_sha256":fingerprint(body)}
