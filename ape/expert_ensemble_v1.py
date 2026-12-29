"""Research-only delayed expert aggregation. No live routes, registry mutation or scorer edits."""
import math
from copy import deepcopy
from .core import fingerprint, finite_number
from .versioned_evidence import utc
from .delayed_feedback_v1 import DelayedLabelJournal

POLICIES = ("C", "EQUAL", "EXP", "FIXED_SHARE")


def _prob(x):
    return finite_number(x) and 0 <= x <= 1


def _lse(xs):
    m = max(xs)
    return m + math.log(math.fsum(math.exp(x-m) for x in xs))


def _normalize(logw):
    z = _lse(list(logw.values()))
    return {k: v-z for k, v in logw.items()}


def _active_weights(logw, active):
    """Normalize on participating experts only, including tiny-weight sleepers."""
    z = _lse([logw[k] for k in active])
    w = {k: math.exp(logw[k]-z) for k in active}
    total = math.fsum(w.values())
    return {k: val/total for k, val in w.items()}


def _loss(p, y):
    return (p-y)**2


def _step(logw, probs, y, eta, share):
    """Conditional multiplicative loss reweighting; retain inactive mass.

    Fixed share is a uniform mixing step after each eligible first feedback.
    For missing expert predictions no loss is invented. This is an explicit
    active-mass heuristic, NOT a claim of BOA/ML-Poly equivalence or regret bound.
    """
    active = [k for k in logw if probs[k] is not None]
    oldmass = _lse([logw[k] for k in active])
    changed = {k: logw[k]-eta*_loss(probs[k], y) for k in active}
    newmass = _lse(list(changed.values()))
    out = {k: (changed[k]-newmass+oldmass if k in changed else logw[k])
           for k in logw}
    if share == 1:
        return {k: -math.log(len(logw)) for k in logw}
    if share > 0:
        uniform = math.log(share) - math.log(len(logw))
        out = {k: _lse([math.log1p(-share)+v, uniform]) for k, v in out.items()}
    return _normalize(out)


def _config(expert_ids, baseline, eta, share):
    if (type(expert_ids) not in (tuple, list) or not 1 <= len(expert_ids) <= 64 or
            any(type(k) is not str or not k.strip() or len(k) > 256 for k in expert_ids) or
            len(set(expert_ids)) != len(expert_ids) or baseline not in expert_ids):
        raise ValueError("locked experts and baseline required")
    if not finite_number(eta) or not 0 <= eta <= 5 or not _prob(share):
        raise ValueError("bounded dev-frozen learning parameters")
    return {"expert_ids": sorted(expert_ids), "baseline": baseline,
            "eta": float(eta), "share": float(share)}


class OfflineExpertEnsemble:
    """Deterministic research ensemble and replay checkpoint on explicit timestamps."""
    def __init__(self, expert_ids, baseline, eta, share):
        self._cfg = _config(expert_ids, baseline, eta, share)
        self._journal = DelayedLabelJournal()

    def _validate_probs(self, probs):
        if (type(probs) is not dict or set(probs) != set(self._cfg["expert_ids"]) or
                any(v is not None and not _prob(v) for v in probs.values()) or
                probs[self._cfg["baseline"]] is None):
            raise ValueError("locked expert set; known C baseline required")

    def weight_trace(self, cutoff):
        """First feedback only. No visibility of equal/future receipt timestamps."""
        utc(cutoff)
        ids = self._cfg["expert_ids"]
        initial = {k: -math.log(len(ids)) for k in ids}
        exponential, fixed = initial.copy(), initial.copy()
        trace = []
        for row in self._journal.matured(cutoff):
            pred, label = row["prediction"], row["label"]
            probs, y = pred["expert_probabilities"], label["value"]
            self._validate_probs(probs)
            before = {"EXP": {k: math.exp(v) for k, v in exponential.items()},
                      "FIXED_SHARE": {k: math.exp(v) for k, v in fixed.items()}}
            exponential = _step(exponential, probs, y, self._cfg["eta"], 0)
            fixed = _step(fixed, probs, y, self._cfg["eta"], self._cfg["share"])
            after = {"EXP": {k: math.exp(v) for k, v in exponential.items()},
                     "FIXED_SHARE": {k: math.exp(v) for k, v in fixed.items()}}
            trace.append({"prediction_id": pred["prediction_id"],
                          "prediction_sha256": pred["prediction_sha256"],
                          "label_version": label["label_version"], "label": y,
                          "available_at": label["available_at"], "received_at": row["received_at"],
                          "expert_brier": {k: _loss(v,y) if v is not None else None for k,v in probs.items()},
                          "before": before, "after": after})
        return {"trace": trace, "log_weights": {"EXP": exponential, "FIXED_SHARE": fixed}}

    def predict(self, prediction_id, cutoff, target_end, expert_probabilities):
        self._validate_probs(expert_probabilities)
        probs = deepcopy(expert_probabilities)
        active = [k for k in self._cfg["expert_ids"] if probs[k] is not None]
        state = self.weight_trace(cutoff)["log_weights"]
        weights = {"C": {self._cfg["baseline"]: 1.0},
                   "EQUAL": {k: 1/len(active) for k in active},
                   "EXP": _active_weights(state["EXP"], active),
                   "FIXED_SHARE": _active_weights(state["FIXED_SHARE"], active)}
        issued = {k: min(1.0, max(0.0, math.fsum(probs[e]*w for e,w in ww.items())))
                  for k,ww in weights.items()}
        return self._journal.predict({"prediction_id": prediction_id, "cutoff": cutoff,
                                      "target_end": target_end, "expert_probabilities": probs,
                                      "issued_probabilities": issued, "effective_weights": weights})

    def receive(self, label, received_at):
        return self._journal.receive(label, received_at)

    def pending(self, cutoff):
        return self._journal.pending(cutoff)

    def revision_sensitivity(self, cutoff):
        return self._journal.latest_revisions(cutoff)

    def scores(self, cutoff):
        """Matched all-known origins; regret on complete identical expert cohort.

        NLL uses explicit 1e-12 clip (diagnostic only). Revision sensitivity is
        separate. This is not a substitute for the independent benchmark gate.
        """
        rows = self._journal.matured(cutoff)
        ids = self._cfg["expert_ids"]
        n = len(rows)
        complete = [r for r in rows if all(v is not None for v in
                                          r["prediction"]["expert_probabilities"].values())]
        expert_brier = {k: math.fsum(_loss(r["prediction"]["expert_probabilities"][k],
                                           r["label"]["value"]) for r in complete)/len(complete)
                        if complete else None for k in ids}
        best = min(ids, key=lambda k: (expert_brier[k],k)) if complete else None
        out = {}
        for policy in POLICIES:
            losses = [_loss(r["prediction"]["issued_probabilities"][policy], r["label"]["value"])
                      for r in rows]
            base = [_loss(r["prediction"]["issued_probabilities"]["C"], r["label"]["value"])
                    for r in rows]
            nll = []
            for r in rows:
                y = r["label"]["value"]
                p = min(1-1e-12, max(1e-12, r["prediction"]["issued_probabilities"][policy]))
                nll.append(-math.log(p if y else 1-p))
            common_loss = math.fsum(_loss(r["prediction"]["issued_probabilities"][policy],
                                           r["label"]["value"]) for r in complete)
            out[policy] = {"brier": math.fsum(losses)/n if n else None,
                           "nll": math.fsum(nll)/n if n else None,
                           "adverse_vs_C": sum(a>b+1e-12 for a,b in zip(losses,base)),
                           "favorable_vs_C": sum(a<b-1e-12 for a,b in zip(losses,base)),
                           "regret_sum_vs_best_fixed_complete": common_loss-len(complete)*expert_brier[best]
                           if best is not None else None}
        return {"matched": n, "positives": sum(r["label"]["value"] for r in rows),
                "complete_expert_matched": len(complete), "best_fixed_complete": best,
                "fixed_expert_brier_complete": expert_brier,
                "participation": {k: sum(r["prediction"]["expert_probabilities"][k] is not None
                                          for r in rows)/n if n else None for k in ids},
                "policy": out}

    def checkpoint(self):
        body = {"schema": "APE.OfflineExpertEnsemble.v1", "config": deepcopy(self._cfg),
                "journal": self._journal.checkpoint()}
        return {**body, "sha256": fingerprint(body)}

    @classmethod
    def restore(cls, checkpoint):
        if type(checkpoint) is not dict or set(checkpoint) != {"schema","config","journal","sha256"}:
            raise ValueError("ensemble checkpoint fields")
        body = {k:v for k,v in checkpoint.items() if k != "sha256"}
        if body["schema"] != "APE.OfflineExpertEnsemble.v1" or fingerprint(body) != checkpoint["sha256"]:
            raise ValueError("ensemble checkpoint hash/schema")
        cfg = body["config"]
        if type(cfg) is not dict or set(cfg) != {"expert_ids","baseline","eta","share"}:
            raise ValueError("ensemble config fields")
        # Validate journal separately, then recompute every forecast and receipt.
        journal = DelayedLabelJournal.restore(body["journal"]).checkpoint()
        obj = cls(**cfg)
        for event in journal["events"]:
            if event["kind"] == "PREDICT":
                p = event["prediction"]
                actual = obj.predict(p["prediction_id"],p["cutoff"],p["target_end"],p["expert_probabilities"])
                if actual != p:
                    raise ValueError("recomputed prediction mismatch")
            elif obj.receive(event["label"],event["received_at"]) != event:
                raise ValueError("recomputed receipt mismatch")
        if obj.checkpoint() != checkpoint:
            raise ValueError("ensemble checkpoint replay mismatch")
        return obj


def catalog_expert_probabilities(history, origin):
    """Opt-in bridge to existing common model catalog, with strict day cutoff.

    Day-level historical archives are caller-provenanced, not verified PIT.
    Refuse equality here even though the legacy catalog permits it. Return
    exact native catalog model IDs/probabilities and its own SHA; callers lock
    C from disjoint development evidence, not from this query's unknown label.
    Other expert types remain unavailable unless supplied by separate adapter.
    """
    from .paired_probability_v1 import model_catalog
    from .probability_candidate_v1 import validate_history
    rows, cutoff = validate_history(history, origin)
    if any(a >= cutoff for _, a, _ in rows):
        raise ValueError("same-day label order unproved for offline ensemble")
    catalog = model_catalog(history, origin)
    return {"catalog": catalog, "expert_probabilities": deepcopy(catalog["model_probabilities"]),
            "automatic_dispatch": False, "evidence_lane": "CALLER_PROVENANCED_HISTORICAL"}
