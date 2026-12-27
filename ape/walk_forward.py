"""P103/P104 deterministic historical-only walk-forward candidate workflow.

Half-open raw origin partitions, strictly published labels before each raw
boundary. Unknown label availability is never fabricated as a timestamp.
Model fitting receives only admitted train/development copies, not the held
catalog. Evaluation is a separate step after all origin predictions exist.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from .core import canonical_json, code_fingerprint, fingerprint, parse_json
from .forecast_contract import (digest, fields, identifier, integer, outcome,
                                seal_prediction, target, verify_prediction)
from .model_registry import (BASELINE, CANDIDATES, VERSION as MODEL_VERSION,
                             CandidateUnavailable, fit_candidate, mean,
                             primary_metric, score)
from .validation import Sample, _utc

VERSION = "APE.HistoricalWalkForward.v2"
MAX_TARGETS = 10000
MAX_OBSERVATIONS = 50000
MAX_PREDICTIONS = 50000


def config(value):
    fields(value, ("train_origins", "development_origins", "expanding", "step_origins",
                   "recent_sizes", "max_fit_attempts", "candidates"))
    c = dict(value)
    for key in ("train_origins", "development_origins", "step_origins"):
        c[key] = integer(value[key], 1, MAX_TARGETS)
    if type(c["expanding"]) is not bool:
        raise ValueError("expanding must be boolean")
    c["max_fit_attempts"] = integer(value["max_fit_attempts"], 1, 16)
    if type(c["recent_sizes"]) is not list or not 1 <= len(c["recent_sizes"]) <= 16:
        raise ValueError("bounded recent size grid required")
    c["recent_sizes"] = [integer(v, 1, MAX_TARGETS) for v in c["recent_sizes"]]
    if len(set(c["recent_sizes"])) != len(c["recent_sizes"]):
        raise ValueError("duplicate development candidate size")
    c["candidates"] = _candidate_roster(c["candidates"])
    return c


def _candidate_roster(candidates):
    if type(candidates) is not list or not 1 <= len(candidates) <= len(CANDIDATES):
        raise ValueError("nonempty supported candidate list required")
    if any(type(x) is not str or x not in CANDIDATES for x in candidates) or len(set(candidates)) != len(candidates):
        raise ValueError("duplicate or unknown candidate ID")
    return list(candidates)


def _key(t):
    return (t["series_id"], t["target_definition"], t["horizon_seconds"], fingerprint(t["spec"]))


def _logical_identity(t):
    return (_key(t), t["origin"])


def dataset(targets, observations):
    """Strict target/unit/label-revision identity. A missing row is UNKNOWN."""
    if type(targets) is not list or not 1 <= len(targets) <= MAX_TARGETS:
        raise ValueError("bounded target list required")
    if type(observations) is not list or len(observations) > MAX_OBSERVATIONS:
        raise ValueError("bounded observation revision list required")
    ts = sorted([target(t) for t in targets], key=lambda t: (t["origin"], t["target_id"]))
    by_id = {t["target_id"]: t for t in ts}
    if len(by_id) != len(ts) or len({_logical_identity(t) for t in ts}) != len(ts):
        raise ValueError("duplicate target or ambiguous series/horizon/representation at origin")
    revisions, known_keys = defaultdict(list), set()
    for r in observations:
        fields(r, ("target_id", "revision_id", "available_at", "label"))
        ident = identifier(r["target_id"])
        if ident not in by_id:
            raise ValueError("observation outside registered target universe")
        revision = identifier(r["revision_id"])
        available = None if r["available_at"] is None else _utc(r["available_at"])
        y = outcome(by_id[ident]["spec"], r["label"])
        if available is None and y is not None:
            raise ValueError("known label requires actual availability")
        if available is not None and available < by_id[ident]["target_end"]:
            raise ValueError("label availability precedes target end")
        key = (ident, revision)
        if key in known_keys:
            raise ValueError("duplicate observation revision ID")
        known_keys.add(key)
        if available is not None and any(x["available_at"] == available for x in revisions[ident]):
            raise ValueError("ambiguous revisions with equal availability")
        revisions[ident].append({"target_id": ident, "revision_id": revision,
                                 "available_at": available, "label": y})
    for items in revisions.values():
        items.sort(key=lambda r: (r["available_at"] is not None, r["available_at"] or "", r["revision_id"]))
    return ts, revisions


def _visible(revisions, t, cutoff, *, inclusive=False):
    """Latest revision actually released by cutoff; null latest stays unknown."""
    eligible, seen, times = [], set(), set()
    for r in revisions.get(t["target_id"], ()):
        fields(r, ("target_id","revision_id","available_at","label"))
        if r["target_id"] != t["target_id"]:
            raise ValueError("observation target mismatch")
        rev = identifier(r["revision_id"])
        if rev in seen:
            raise ValueError("duplicate revision")
        seen.add(rev)
        if r["available_at"] is None:
            if r["label"] is not None:
                raise ValueError("known label requires actual availability")
            continue
        available = _utc(r["available_at"])
        if available < t["target_end"] or available in times:
            raise ValueError("invalid or ambiguous observation availability")
        times.add(available)
        if available <= cutoff if inclusive else available < cutoff:
            eligible.append({**r,"available_at":available,"label":outcome(t["spec"],r["label"])})
    return max(eligible,key=lambda r:r["available_at"]) if eligible else None


def _admit(t, revisions, cutoff):
    if t["target_end"] >= cutoff:
        return None, "TARGET_OVERLAP_PURGED"
    row = _visible(revisions, t, cutoff)
    if row is None or row["label"] is None:
        return None, "LABEL_UNKNOWN_OR_NOT_RELEASED"
    # Reuse native Sample invariant for actual known availability; no sentinel
    # timestamp invented for an unreleased/unknown observation.
    Sample(t["target_id"], t["series_id"], t["origin"], t["target_end"], row["available_at"])
    if row["available_at"] >= cutoff:
        raise ValueError("inadmissible label in fit")
    return {"target": t, "revision_id": row["revision_id"], "available_at": row["available_at"],
            "label": row["label"]}, None


def walk_forward_folds(targets, c):
    """Raw origin windows, one evaluation origin per fold, no overlapping tests."""
    origins = sorted({t["origin"] for t in targets})
    width = c["train_origins"] + c["development_origins"]
    if len(origins) <= width:
        raise ValueError("insufficient raw origins for any scheduled fold")
    by_origin = defaultdict(list)
    for t in targets:
        by_origin[t["origin"]].append(t)
    for i in range(width, len(origins), c["step_origins"]):
        first_dev = i - c["development_origins"]
        first_train = 0 if c["expanding"] else first_dev - c["train_origins"]
        flat = lambda start, stop: [t for origin in origins[start:stop] for t in by_origin[origin]]
        yield {"origin": origins[i], "development_start": origins[first_dev],
               "train": flat(first_train, first_dev), "development": flat(first_dev, i),
               "test": by_origin[origins[i]]}


def _fit(name, current, train, dev, c, train_cutoff):
    try:
        return fit_candidate(name, current, train, dev, train_cutoff=train_cutoff,
                             recent_sizes=c["recent_sizes"], max_fit_attempts=c["max_fit_attempts"]), None, 0
    except CandidateUnavailable as exc:
        return None, exc.reason, exc.attempts
    except (ArithmeticError, RuntimeError) as exc:
        # Bounded native numerical fit failure is a recorded attempt, not replay.
        return None, "NATIVE_NUMERICAL_FAILURE", 1


def _prediction(current, name, fit, reason, attempts, base, source, protocol_sha, code_sha):
    state = "PREDICT" if fit else "BASELINE" if base else "ABSTAIN"
    actual = fit or base
    if not fit and not reason:
        raise ValueError("unexplained model failure")
    if state == "ABSTAIN":
        model = {"candidate_id": name, "version": MODEL_VERSION, "failure_reason": reason,
                 "fit_attempt_count": attempts}
        actual_id, model_sha, dist = name, fingerprint(model), None
    else:
        model = actual["model"]
        actual_id, model_sha, dist = model["candidate_id"], actual["model_sha256"], actual["distribution"]
    available = max((r["available_at"] for r in source["train"] + source["development"]),
                    default=current["origin"])
    record = seal_prediction({"target": current, "candidate_id": name, "baseline_id": BASELINE,
                              "model_id": actual_id, "model_version": MODEL_VERSION,
                              "model_sha256": model_sha, "source_sha256": fingerprint(source),
                              "protocol_sha256": protocol_sha, "code_sha256": code_sha,
                              "available_at": available, "distribution": dist, "state": state,
                              "reason": None if fit else reason,
                              "uncertainty": "Declared predictive representation only; no parameter confidence or joint horizon claim",
                              "evidence_lane": "HISTORICAL_ONLY", "formal_gate_advanced": False})
    return {"prediction": record, "actual_model": model, "attempted_fit_count":
            fit["model"]["fit_attempt_count"] if fit else attempts,
            "failure_reason": None if fit else reason}


def issue_forecasts(targets, revisions, c, provenance):
    """Issue all scheduled targets without using their outcomes in model fit."""
    protocol = {"version": VERSION, "config": c, "provenance": provenance,
                "score_contract": "representation-specific proper score; no cross-kind pooling",
                "evidence_lane": "HISTORICAL_ONLY", "formal_gate_advanced": False}
    protocol_sha, code_sha = fingerprint(protocol), code_fingerprint()
    output, seen = [], set()
    for fold in walk_forward_folds(targets, c):
        for current in fold["test"]:
            if current["target_id"] in seen:
                raise ValueError("overlapping evaluated origin")
            seen.add(current["target_id"])
            if (len(output)+1)*(len(c["candidates"])+1) > MAX_PREDICTIONS:
                raise ValueError("bounded prediction capacity exceeded")
            admitted, excluded = {"train": [], "development": []}, []
            for part, cutoff in (("train", fold["development_start"]), ("development", fold["origin"])):
                for label_target in fold[part]:
                    if _key(label_target) != _key(current):
                        continue
                    lab, reason = _admit(label_target, revisions, cutoff)
                    if lab:
                        admitted[part].append(lab)
                    else:
                        excluded.append({"target_id": label_target["target_id"], "partition": part, "reason": reason})
            train, dev = admitted["train"], admitted["development"]
            # The actual timestamp label catalog of held/new revisions is not
            # bound into an issuance. Only visible matched revisions and raw
            # boundary/exclusion metadata are committed.
            source = {"target": current, "provenance": provenance, "train": train, "development": dev,
                      "excluded": excluded, "raw_boundary": {"development_start": fold["development_start"], "origin": fold["origin"]}}
            base, reason, attempts = _fit(BASELINE, current, train, dev, c, fold["development_start"])
            candidates = [_prediction(current, BASELINE, base, reason, attempts, None, source, protocol_sha, code_sha)]
            for name in c["candidates"]:
                fit, reason, attempts = _fit(name, current, train, dev, c, fold["development_start"])
                candidates.append(_prediction(current, name, fit, reason, attempts, base, source, protocol_sha, code_sha))
            bundle = {"source": source, "source_sha256": fingerprint(source), "forecasts": candidates}
            output.append({**bundle, "issuance_sha256": fingerprint(bundle)})
    return protocol, output


def _loss(pred, label):
    if pred["distribution"] is None or label is None:
        return None, None
    try:
        return score(pred["target"]["spec"], pred["distribution"], label), None
    except (ArithmeticError, ValueError):
        return None, "NONFINITE_OR_UNAVAILABLE_SCORE"


def _verify_source(source, revisions, *, verify_fit_catalog):
    fields(source, ("target", "provenance", "train", "development", "excluded", "raw_boundary"))
    current = target(source["target"])
    if current != source["target"]:
        raise ValueError("noncanonical source target")
    fields(source["raw_boundary"], ("development_start", "origin"))
    dev = _utc(source["raw_boundary"]["development_start"])
    origin = _utc(source["raw_boundary"]["origin"])
    if not dev < origin or origin != current["origin"]:
        raise ValueError("invalid source raw origin boundaries")
    seen = {current["target_id"]}
    logical_seen = {_logical_identity(current)}
    for part, edge in (("train", dev), ("development", origin)):
        if type(source[part]) is not list:
            raise ValueError("invalid fitted partition")
        previous = None
        for r in source[part]:
            fields(r, ("target", "revision_id", "available_at", "label"))
            t = target(r["target"])
            avail = _utc(r["available_at"])
            ident = t["target_id"]
            order = (t["origin"], ident)
            if (t != r["target"] or ident in seen or _logical_identity(t) in logical_seen or _key(t) != _key(current)
                    or t["origin"] >= edge or t["target_end"] >= edge
                    or not t["target_end"] <= avail < edge or avail != r["available_at"]
                    or part == "development" and t["origin"] < dev
                    or outcome(t["spec"], r["label"]) is None or previous is not None and order <= previous):
                raise ValueError("future, ambiguous or incompatible fitting evidence")
            identifier(r["revision_id"])
            if verify_fit_catalog:
                actual, _ = _admit(t, revisions, edge)
                if actual != r:
                    raise ValueError("fitted label contradicts available revision catalog")
            seen.add(ident)
            logical_seen.add(_logical_identity(t))
            previous = order
    if type(source["excluded"]) is not list:
        raise ValueError("invalid exclusion ledger")
    for row in source["excluded"]:
        fields(row, ("target_id", "partition", "reason"))
        ident = identifier(row["target_id"])
        if ident in seen or row["partition"] not in ("train", "development") or row["reason"] not in (
                "TARGET_OVERLAP_PURGED", "LABEL_UNKNOWN_OR_NOT_RELEASED"):
            raise ValueError("invalid exclusion lineage")
        seen.add(ident)
    return max((r["available_at"] for r in source["train"] + source["development"]), default=origin)


def _verify_model(wrapper, p, source):
    model = wrapper["actual_model"]
    if p["model_sha256"] != fingerprint(model):
        raise ValueError("model attribution hash mismatch")
    integer(wrapper["attempted_fit_count"],0,16)
    if wrapper["failure_reason"] != p["reason"]:
        raise ValueError("failure reason mismatch")
    if p["state"] == "ABSTAIN":
        fields(model, ("candidate_id", "version", "failure_reason", "fit_attempt_count"))
        if (model["candidate_id"] != p["candidate_id"] or model["version"] != p["model_version"]
                or model["failure_reason"] != p["reason"] or model["fit_attempt_count"] != wrapper["attempted_fit_count"]):
            raise ValueError("invalid abstention model reference")
        return
    fields(model, ("candidate_id", "version", "train_ids", "development_ids",
                   "parameters", "fit_attempt_count", "shape", "training_sha256",
                   "development_sha256", "distribution_sha256"))
    if (model["candidate_id"] != p["model_id"] or model["version"] != p["model_version"]
            or model["shape"] != p["target"]["spec"] or
            model["distribution_sha256"] != fingerprint(p["distribution"])):
        raise ValueError("actual model identity or distribution mismatch")
    if p["state"] == "PREDICT" and model["fit_attempt_count"] != wrapper["attempted_fit_count"]:
        raise ValueError("fit attempt mismatch")
    integer(model["fit_attempt_count"],1,16)
    for part, key in (("train","training_sha256"),("development","development_sha256")):
        ids = model[part+"_ids"]
        if type(ids) is not list or any(type(x) is not str for x in ids) or len(set(ids)) != len(ids):
            raise ValueError("invalid model fitting IDs")
        rows = [r for r in source[part] if r["target"]["target_id"] in ids]
        if [r["target"]["target_id"] for r in rows] != ids or fingerprint(rows) != model[key]:
            raise ValueError("model used unadmitted or changed fitting labels")
    if not model["train_ids"]:
        raise ValueError("fitted model has no admitted training labels")


def reconcile_issued(issuances, revisions, *, reconciled_at, verify_fit_catalog=True, declared_candidates=None):
    """Reconcile without fitting. Default checks admitted rows against the
    supplied revision catalog at their actual fit boundaries. Detached
    report verification has only paired outcomes, not that catalog, and
    explicitly opts out of catalog checks; structural checks still apply.
    A declared roster binds the complete per-target comparison, including
    fallback, abstention and unknown outcomes.
    """
    cutoff = _utc(reconciled_at)
    roster = None if declared_candidates is None else {BASELINE, *_candidate_roster(declared_candidates)}
    unique, targets_seen, logical_seen, pairs = {}, set(), set(), []
    registered_ids, registered_logical = {}, {}
    for issuance in issuances:
        fields(issuance, ("source", "source_sha256", "forecasts", "issuance_sha256"))
        body = {k:v for k,v in issuance.items() if k!="issuance_sha256"}
        ident = digest(issuance["issuance_sha256"])
        if fingerprint(body) != ident or fingerprint(issuance["source"]) != issuance["source_sha256"]:
            raise ValueError("issuance integrity mismatch")
        if ident in unique:
            if canonical_json(unique[ident]) != canonical_json(issuance):
                raise ValueError("conflicting duplicate issuance")
            continue
        unique[ident] = issuance
        source = issuance["source"]
        available = _verify_source(source, revisions, verify_fit_catalog=verify_fit_catalog)
        for t in [source["target"]] + [r["target"] for r in source["train"] + source["development"]]:
            tid, logical = t["target_id"], _logical_identity(t)
            if (tid in registered_ids and registered_ids[tid] != t
                    or logical in registered_logical and registered_logical[logical] != tid):
                raise ValueError("conflicting issue or fitting target logical identity")
            registered_ids[tid] = t
            registered_logical[logical] = tid
        forecasts, wrappers = {}, {}
        for wrapper in issuance["forecasts"]:
            fields(wrapper, ("prediction", "actual_model", "attempted_fit_count", "failure_reason"))
            p = verify_prediction(wrapper["prediction"])
            if p["source_sha256"] != issuance["source_sha256"] or p["available_at"] != available:
                raise ValueError("prediction source/availability attribution mismatch")
            if p["target"] != issuance["source"]["target"] or p["candidate_id"] in forecasts:
                raise ValueError("duplicate candidate or wrong target")
            _verify_model(wrapper,p,issuance["source"])
            forecasts[p["candidate_id"]] = p
            wrappers[p["candidate_id"]] = wrapper
        if roster is not None and set(forecasts) != roster:
            raise ValueError("incomplete or unexpected declared candidate roster")
        if BASELINE not in forecasts:
            raise ValueError("baseline prediction missing")
        base = forecasts[BASELINE]
        if base["state"] == "BASELINE" or set(forecasts)-{BASELINE}-set(CANDIDATES):
            raise ValueError("invalid baseline or candidate identity")
        for name,p in forecasts.items():
            if p["baseline_id"] != BASELINE or p["protocol_sha256"] != base["protocol_sha256"] or p["code_sha256"] != base["code_sha256"]:
                raise ValueError("inconsistent forecast comparison contract")
            if p["state"] == "BASELINE" and (p["distribution"] != base["distribution"] or
                      wrappers[name]["actual_model"] != wrappers[BASELINE]["actual_model"]):
                raise ValueError("fallback does not equal committed baseline")
        t = base["target"]
        if t["target_id"] in targets_seen or _logical_identity(t) in logical_seen:
            raise ValueError("conflicting issue for same target")
        targets_seen.add(t["target_id"])
        logical_seen.add(_logical_identity(t))
        revision = _visible(revisions, t, cutoff, inclusive=True) if cutoff >= t["target_end"] else None
        y = revision["label"] if revision else None
        b_loss, b_error = _loss(base, y)
        for name,p in forecasts.items():
            if name == BASELINE:
                continue
            c_loss,c_error = _loss(p,y)
            paired = b_loss is not None and c_loss is not None
            pairs.append({"target_id":t["target_id"],"series_id":t["series_id"],"target_definition":t["target_definition"],
                          "origin":t["origin"],"target_end":t["target_end"],"horizon_seconds":t["horizon_seconds"],
                          "representation":t["spec"]["kind"],"shape_sha256":fingerprint(t["spec"]),
                          "metric":primary_metric(t["spec"]),"candidate_id":name,"baseline_id":BASELINE,
                          "candidate_state":p["state"],"candidate_reason":p["reason"],"baseline_state":base["state"],
                          "outcome_status":"RESOLVED" if y is not None else "UNKNOWN",
                          "outcome":y,"revision_id":revision["revision_id"] if revision else None,
                          "label_available_at":revision["available_at"] if revision else None,
                          "candidate_loss":c_loss if paired else None,"baseline_loss":b_loss if paired else None,
                          "paired":paired,"loss_error":c_error or b_error})
    return pairs


def summarize_pairs(pairs, candidates):
    """Do not rank compared candidates on different coverage.
    Common-cohort means are descriptive, separate for every shape/series/horizon.
    """
    groups = defaultdict(list)
    for r in pairs:
        key = (r["series_id"],r["target_definition"],r["horizon_seconds"],r["representation"],r["shape_sha256"],r["metric"])
        groups[key].append(r)
    out=[]
    for key, rows in sorted(groups.items()):
        by_case=defaultdict(dict)
        for row in rows:
            if row["candidate_id"] in by_case[row["target_id"]]:
                raise ValueError("duplicate candidate pair")
            by_case[row["target_id"]][row["candidate_id"]]=row
        if any(set(v)!=set(candidates) for v in by_case.values()):
            raise ValueError("incomplete candidate pair table")
        for case in by_case.values():
            first=next(iter(case.values()))
            for row in case.values():
                if any(row[k] != first[k] for k in ("origin","target_end","outcome_status",
                        "outcome","revision_id","label_available_at","baseline_state")):
                    raise ValueError("candidate rows do not refer to identical observed case")
                if row["paired"] and (row["candidate_state"]=="ABSTAIN" or row["baseline_state"]=="ABSTAIN"
                        or row["outcome_status"]!="RESOLVED"
                        or row["candidate_loss"] is None or row["baseline_loss"] is None):
                    raise ValueError("invalid paired loss coverage")
            baselines={r["baseline_loss"] for r in case.values() if r["paired"]}
            if len(baselines)>1:
                raise ValueError("paired baselines differ for same observed case")
        common={tid for tid, r in by_case.items() if all(r[n]["paired"] for n in candidates)}
        entries=[]
        for name in candidates:
            own=[r for r in rows if r["candidate_id"]==name]
            matched=[r for r in own if r["paired"]]
            joint=[r for r in own if r["target_id"] in common]
            entries.append({"candidate_id":name,"requested":len(own),"predicted":sum(r["candidate_state"]=="PREDICT" for r in own),
                            "fallback":sum(r["candidate_state"]=="BASELINE" for r in own),
                            "abstained":sum(r["candidate_state"]=="ABSTAIN" for r in own),
                            "unknown":sum(r["outcome_status"]=="UNKNOWN" for r in own),
                            "paired_count":len(matched),"own_paired_candidate_loss":mean([r["candidate_loss"] for r in matched]),
                            "own_paired_baseline_loss":mean([r["baseline_loss"] for r in matched]),
                            "common_count":len(joint),"common_candidate_loss":mean([r["candidate_loss"] for r in joint]),
                            "common_baseline_loss":mean([r["baseline_loss"] for r in joint]),
                            "common_mean_difference":mean([r["candidate_loss"]-r["baseline_loss"] for r in joint]),
                            "common_adverse":sum(r["candidate_loss"]>r["baseline_loss"] for r in joint)})
        out.append({"series_id":key[0],"target_definition":key[1],"horizon_seconds":key[2],"representation":key[3],"shape_sha256":key[4],
                    "metric":key[5],"common_target_ids":sorted(common),"candidates":entries,
                    "ranking":"NO_AUTOMATIC_SELECTION; compare common cohort only; no independent-sample CI claim"})
    return out


def run(payload):
    fields(payload, ("config","provenance","targets","observations","reconciled_at"))
    c=config(payload["config"])
    provenance=payload["provenance"]
    fields(provenance,("source_url","license","timezone","availability_basis"))
    provenance={k:identifier(v) for k,v in provenance.items()}
    ts, revisions=dataset(payload["targets"],payload["observations"])
    protocol, issuances=issue_forecasts(ts,revisions,c,provenance)
    pairs=reconcile_issued(issuances,revisions,reconciled_at=payload["reconciled_at"],
                           declared_candidates=c["candidates"])
    body={"version":VERSION,"evidence_lane":"HISTORICAL_ONLY","formal_gate_advanced":False,
          "protocol":protocol,"protocol_sha256":fingerprint(protocol),
          "snapshot_sha256":fingerprint({"targets":ts,"observations":[r for ident in sorted(revisions) for r in revisions[ident]]}),
          "reconciled_at":_utc(payload["reconciled_at"]),"issuances":issuances,
          "paired_rows":pairs,"comparison_groups":summarize_pairs(pairs,c["candidates"]),
          "target_count":len(ts),"issued_target_count":len(issuances),
          "skipped_target_ids":sorted({t["target_id"] for t in ts}-{i["source"]["target"]["target_id"] for i in issuances}),
          "limitations":"Retrospective caller-declared availability; no source authorization, independent timestamp, blind/prospective or calibration claim."}
    return {**parse_json(canonical_json(body)),"run_sha256":fingerprint(body)}


def synthetic_fixture():
    """Fresh deterministic complete and delayed/UNKNOWN multi-kind fixture."""
    labels = {
        "binary": lambda i: i % 2,
        "binary_constant": lambda i: 1,
        "multiclass": lambda i: ["a","b","c"][i%3],
        "count": lambda i: i%5,
        "quantile": lambda i: float(i%7-3),
        "joint": lambda i: [float(i%4),float((i*3)%5)],
        "marginal": lambda i: [float(i%4),float((i*3)%5)],
    }
    specs={"binary":{"kind":"binary"},"binary_constant":{"kind":"binary"},
           "multiclass":{"kind":"multiclass","classes":["a","b","c"]},
           "count":{"kind":"count","max_count":4},
           "quantile":{"kind":"quantile","levels":[.1,.5,.9]},
           "joint":{"kind":"joint_empirical","components":["x","y"]},
           "marginal":{"kind":"marginal_quantiles","components":["x","y"],"levels":[.1,.5,.9]}}
    start=datetime(2024,1,1,tzinfo=timezone.utc)
    stamp=lambda d:d.isoformat().replace("+00:00","Z")
    targets,obs=[],[]
    for i in range(15):
        t=start+timedelta(days=i)
        for name,kind in specs.items():
            for days in ([1,2] if name=="binary" else [1]):
                ident=f"{name}-{days}-{i:02d}"
                end=t+timedelta(days=days)
                targets.append({"target_id":ident,"series_id":name,"target_definition":"Synthetic deterministic "+name+" outcome", "origin":stamp(t),
                                "target_start":stamp(t+timedelta(hours=1)),"target_end":stamp(end),
                                "horizon_seconds":days*86400,"spec":kind})
                if i==12 and name=="count":
                    continue
                available=end+timedelta(hours=2 if i%6!=0 else 30)
                obs.append({"target_id":ident,"revision_id":"r1","available_at":stamp(available),
                            "label":labels[name](i)})
                if i==2 and name=="binary" and days==1:
                    obs.append({"target_id":ident,"revision_id":"late","available_at":stamp(end+timedelta(days=30)),
                                "label":1-labels[name](i)})
    return {"config":{"train_origins":5,"development_origins":3,"expanding":True,"step_origins":1,
                      "recent_sizes":[2,4],"max_fit_attempts":2,"candidates":list(CANDIDATES)},
            "provenance":{"source_url":"synthetic:ape-v2-fixture","license":"original deterministic fixture",
                          "timezone":"UTC","availability_basis":"synthetic declared observation releases"},
            "targets":targets,"observations":obs,"reconciled_at":stamp(start+timedelta(days=17))}
