"""Bounded native comparators and honest P91 source-capability inventory.

No dynamic imports, third-party runtimes, scheduler or separate storage.
The catalog distinguishes executable models from reusable arithmetic and
research-only records. Only explicit V2 candidates can run in this engine.
"""
from collections import Counter
from dataclasses import asdict
from fractions import Fraction
import math

from .core import fingerprint, timestamp
from .validation import _utc
from .forecast_contract import (MAX_DRAWS, REPRESENTATIONS, distribution, integer,
                                outcome, spec, target)
from .logistic import fit_logistic
from .mathematics import (binary_brier, multiclass_brier, quantile_forecast_metrics,
                          empirical_energy_score)

BASELINE = "empirical"
CANDIDATES = ("recent", "development_recent", "binary_logistic_trend")
RUNNABLE = (BASELINE, *CANDIDATES)
VERSION = "APE.NativeCandidates.v1"
TEST_COMMAND = "python -m unittest discover -s tests -p test_prediction_v2.py"


class CandidateUnavailable(ValueError):
    """A bounded candidate cannot run; retain precise reason and attempt count."""

    def __init__(self, reason, attempts=0):
        super().__init__(reason)
        self.reason = reason
        self.attempts = attempts


def registry():
    """Static source-linked catalog, not an installation or scientific claim."""
    model_rows = []
    for ident, kinds, condition, cost in (
        (BASELINE, REPRESENTATIONS, "At least one admitted train label per series/horizon/shape",
         "one empirical fit; joint last <=128 complete vectors"),
        ("recent", REPRESENTATIONS, "At least one admitted recent label",
         "one empirical fit on predeclared suffix"),
        ("development_recent", REPRESENTATIONS, "Known development outcomes and candidate grid within budget",
         "one train-only empirical fit per grid point; no development refit"),
        ("binary_logistic_trend", ("binary",), "Binary nonconstant chronological trend; native logistic bounds",
         "one bounded native logistic fit, no external predictors"),
    ):
        model_rows.append({
            "id": ident, "kind": "COMPLETE_MODEL", "status": "RUNNABLE_V2",
            "target_kinds": list(kinds), "conditions": condition, "cost": cost,
            "fallback": "ABSTAIN" if ident == BASELINE else BASELINE,
            "entrypoint": "ape.model_registry.fit_candidate",
            "reproduce": TEST_COMMAND,
            "evidence": "P91 #8111757529; P101-104 executable tests (technical only)",
        })
    model_rows.append({
        "id": "historical_binary_v1", "kind": "COMPLETE_MODEL", "status": "RUNNABLE_EXISTING",
        "target_kinds": ["binary"], "conditions": "Original historical v1 inputs and temporal feature availability",
        "cost": "native bounded logistic/Platt per origin", "fallback": "v1 beta posterior mean or abstain",
        "entrypoint": "tools/run_historical.py",
        "reproduce": "python -m unittest discover -s tests -p test_historical.py",
        "evidence": "PR67 #8111752366; P91 #8111757529",
    })
    # Exact current source discovered in P91; these are not whole models.
    primitives = (
        ("Q_POOL_EQUAL", "ape/mathematics.py:pooled_empirical_quantiles", ["quantile"], "test_mathematics.py", "7984125261", "equal empirical residual pool; bounded input"),
        ("Q_POOL_WEIGHTED", "ape/mathematics.py:weighted_empirical_quantiles", ["quantile"], "test_mathematics.py", "7986966288", "weighted residual pool, caller owns provenance"),
        ("Q_SCORES", "ape/mathematics.py:quantile_forecast_metrics,weighted_interval_score", ["quantile"], "test_mathematics.py", "7992327761", "valid ordered levels; WIS symmetric"),
        ("ENERGY", "ape/mathematics.py:empirical_energy_score", ["joint_empirical"], "test_mathematics.py", "8061228444", "aligned finite vectors; quadratic draw cost"),
        ("CRPS", "ape/mathematics.py:empirical_crps", ["continuous_empirical_law"], "test_mathematics.py", "8063909838", "empirical scalar law, not quantile model"),
        ("BINARY_SCORE", "ape/mathematics.py:binary_brier,binary_log_loss,multiclass_brier", ["binary","multiclass"], "test_mathematics.py", "8111757529", "explicit target conventions"),
        ("DEPENDENCE_CI", "ape/mathematics.py:paired_block_bootstrap", list(REPRESENTATIONS), "test_dependence_metrics.py", "8111757529", "matched chronological pairs and declared block/seed"),
        ("BRIER_GROUPED", "ape/mathematics.py:brier_decomposition", ["binary"], "test_mathematics.py", "8065821332", "grouped descriptive reliability"),
        ("PIT_FEATURES", "ape/features.py:asof_series,build_causal_features", list(REPRESENTATIONS), "test_features.py", "8111757529", "exact availability and revision metadata"),
        ("TEMPORAL_SPLIT", "ape/validation.py:chronological_split,rolling_origin_splits,audit_features", list(REPRESENTATIONS), "test_validation.py", "8111757529", "raw origin windows; purge label overlap"),
        ("LOGISTIC", "ape/logistic.py:fit_logistic", ["binary"], "test_logistic.py", "8111757529", "finite nonconstant predictors, two classes"),
        ("CALIBRATION", "ape/calibration.py:fit_isotonic_calibrator,fit_platt_calibrator,evaluate_calibration", ["binary"], "test_calibration.py", "8111757529", "separate calibration window"),
        ("PROSPECTIVE_CONTRACT", "ape/prospective.py:seal_forecast_manifest,verify_forecast_manifest,reconcile_manifest", ["binary","quantile"], "test_prospective.py", "8111757529", "v1 pure contract, not launch authority"),
        ("TYPED_REFERENCE", "ape/research_memory.py:seal_typed_evidence,verify_typed_evidence", [], "test_typed_evidence.py", "8096854320", "declared evidence metadata only"),
        ("TYPED_CLI", "ape/dashboard.py:summarize_typed_evidence,render_typed_evidence", [], "test_typed_evidence.py", "8096854320", "metadata consumer, not a model"),
        ("LOTTERY_NULL", "ape/randomness.py:subset_randomness_battery,subset_randomness_chunk,combine_randomness_chunks", [], "test_randomness.py", "8111757529", "public fair-null diagnostics, no wager"),
        ("BOUNDED_FORMULA", "ape/bounded_formula.py:evaluate_expression", [], "test_bounded_formula.py", "8111757529", "bounded arithmetic only, not search engine"),
    )
    for ident, path, kinds, test, receipt, condition in primitives:
        model_rows.append({"id": ident, "kind": "PRIMITIVE", "status": "SOURCE_VERIFIED_P91",
                           "target_kinds": kinds, "conditions": condition,
                           "cost": "bounded native primitive; caller owns trial budget",
                           "fallback": "caller-selected baseline or abstain", "entrypoint": path,
                           "reproduce": f"python -m unittest discover -s tests -p {test}",
                           "evidence": f"P91 #8111757529; #{receipt}"})
    for ident, kinds, evidence in (
        ("pysr", ["continuous_regression"], "FF01 #7978821161"),
        ("chronos", ["quantile"], "FF03 #7978266734"),
        ("hgb", ["binary"], "FF02/05 #7946681172/#7950042697"),
        ("ets", ["quantile"], "FF36 #8056488390"),
        ("nb2", ["unbounded_count"], "FF59B/70 #8091686829/#8095994887"),
        ("competing_hazard", ["marked_first_event"], "FF94-97 #8099693203"),
    ):
        model_rows.append({"id": ident, "kind": "RESEARCH_REFERENCE",
                           "status": "DOCUMENTED_NOT_INTEGRATED",
                           "target_kinds": kinds, "conditions": "See original cohort and limitations",
                           "cost": "not runnable or budgeted here", "fallback": BASELINE,
                           "entrypoint": None, "reproduce": None, "evidence": evidence})
    return {"version": "APE.ModelCapabilityInventory.v1", "evidence_lane": "HISTORICAL_ONLY",
            "p91_receipt": "8111757529", "formal_gate_advanced": False, "entries": model_rows}


def primary_metric(shape):
    return {"binary": "binary_brier", "multiclass": "multiclass_brier_sum",
            "count": "bounded_count_nll", "quantile": "mean_pinball",
            "joint_empirical": "empirical_energy_beta1",
            "marginal_quantiles": "mean_marginal_pinball_not_joint"}[spec(shape)["kind"]]


def mean(values):
    if not values:
        return None
    return math.fsum(v / len(values) for v in values)


def score(shape, prediction, value):
    """Same declared representation; no score for an unknown label."""
    shape = spec(shape)
    p = distribution(shape, prediction)
    y = outcome(shape, value)
    if y is None:
        raise ValueError("unknown outcome must not be scored")
    k = shape["kind"]
    if k == "binary":
        loss = binary_brier([p["p"]], [y])
    elif k == "multiclass":
        loss = multiclass_brier([p["probabilities"]], [shape["classes"].index(y)])
    elif k == "count":
        mass = p["probabilities"][y]
        if mass <= 0:
            raise ValueError("zero mass at observed count; infinite NLL not finite score")
        loss = -math.log(mass)
    elif k == "quantile":
        loss = quantile_forecast_metrics([p["values"]], [y], quantiles=shape["levels"])["mean_pinball"]
    elif k == "joint_empirical":
        loss = empirical_energy_score(p["draws"], y)
    else:
        loss = mean([quantile_forecast_metrics([values], [v], quantiles=shape["levels"])["mean_pinball"]
                     for values, v in zip(p["values"], y)])
    return loss


def _type7(values, qs):
    # Exact convex interpolation in binary64 rational values, rounded once.
    values = sorted(Fraction.from_float(float(v)) for v in values)
    result = []
    for q in qs:
        pos = Fraction.from_float(q) * (len(values) - 1)
        lo = pos.numerator // pos.denominator
        w = pos - lo
        hi = min(lo + 1, len(values) - 1)
        result.append(float((1-w)*values[lo] + w*values[hi]))
    return result


def _empirical(shape, labels):
    if not labels:
        raise CandidateUnavailable("NO_ADMITTED_TRAIN_LABEL")
    k = shape["kind"]
    n = len(labels)
    if k == "binary":
        d = {"kind": k, "p": (sum(labels)+1)/(n+2)}
    elif k in ("multiclass", "count"):
        counts = Counter(labels)
        if k == "multiclass":
            support, axis = shape["classes"], "classes"
        else:
            support, axis = range(shape["max_count"] + 1), "max_count"
        d = {"kind": k, axis: shape[axis],
             "probabilities": [(counts[v]+1)/(n+len(support)) for v in support]}
    elif k == "quantile":
        d = {"kind": k, "levels": shape["levels"], "values": _type7(labels, shape["levels"])}
    elif k == "joint_empirical":
        # Explicit finite empirical draw representation, preserve within-vector dependence.
        d = {"kind": k, "components": shape["components"], "draws": labels[-MAX_DRAWS:]}
    else:
        d = {"kind": k, "components": shape["components"], "levels": shape["levels"],
             "values": [_type7(list(col), shape["levels"]) for col in zip(*labels)]}
    return distribution(shape, d)


def _snapshot(candidate, used, development, params, attempts, target_shape, forecast):
    body = {"candidate_id": candidate, "version": VERSION,
            "train_ids": [r["target"]["target_id"] for r in used],
            "development_ids": [r["target"]["target_id"] for r in development],
            "parameters": params, "fit_attempt_count": attempts, "shape": target_shape,
            "training_sha256": fingerprint(used), "development_sha256": fingerprint(development),
            "distribution_sha256": fingerprint(forecast)}
    return {"model": body, "model_sha256": fingerprint(body), "distribution": forecast}


def fit_candidate(candidate, current, train, development, *, train_cutoff, recent_sizes, max_fit_attempts):
    """Fit only the supplied admitted train labels; select a suffix on development.

    No target outcome/revision catalog, no held labels, no global fitted state.
    For selection every grid arm is scored on identical development rows.
    """
    current = target(current)
    shape = current["spec"]
    train_cutoff = _utc(train_cutoff)
    if train_cutoff >= current["origin"]:
        raise ValueError("development boundary must precede forecast")
    # Public fitting API guards source time and target identity independently
    # of the orchestrator. Native models never receive held/revision catalogs.
    seen = set()
    for rows, cutoff, is_dev in ((train, train_cutoff, False), (development, current["origin"], True)):
        previous = None
        for row in rows:
            t = target(row["target"])
            order = (t["origin"], t["target_id"])
            if (t["target_id"] in seen or t["series_id"] != current["series_id"]
                or t["target_definition"] != current["target_definition"]
                or t["horizon_seconds"] != current["horizon_seconds"] or t["spec"] != shape
                or t["origin"] >= cutoff or t["target_end"] >= cutoff
                or not t["target_end"] <= _utc(row["available_at"]) < cutoff
                or (is_dev and t["origin"] < train_cutoff)
                or not is_dev and t["origin"] >= train_cutoff
                or outcome(shape, row["label"]) is None or previous is not None and order <= previous):
                raise ValueError("unadmitted label or wrong partition/order passed to fitter")
            seen.add(t["target_id"])
            previous = order
    if candidate not in RUNNABLE:
        raise CandidateUnavailable("UNKNOWN_OR_NONRUNNABLE_CANDIDATE")
    integer(max_fit_attempts, 1, 16)
    if type(recent_sizes) is not list or not 1 <= len(recent_sizes) <= 16:
        raise ValueError("invalid predeclared recent size grid")
    recent_sizes = [integer(n,1,10000) for n in recent_sizes]
    if len(set(recent_sizes)) != len(recent_sizes):
        raise ValueError("duplicate recent size grid")
    if not train:
        raise CandidateUnavailable("NO_ADMITTED_TRAIN_LABEL")
    labels = [r["label"] for r in train]
    if candidate == BASELINE:
        forecast = _empirical(shape, labels)
        return _snapshot(candidate, train, [], {"method": "empirical_add_one_or_type7",
                         "joint_draw_cap": MAX_DRAWS}, 1, shape, forecast)
    if candidate == "recent":
        used = train[-recent_sizes[0]:]
        forecast = _empirical(shape, [r["label"] for r in used])
        return _snapshot(candidate, used, [], {"recent_size": recent_sizes[0]}, 1, shape, forecast)
    if candidate == "development_recent":
        if len(recent_sizes) > max_fit_attempts:
            raise CandidateUnavailable("PREDECLARED_FIT_BUDGET_EXHAUSTED")
        if not development:
            raise CandidateUnavailable("NO_ADMITTED_DEVELOPMENT_LABEL")
        selections = []
        for width in recent_sizes:
            used = train[-width:]
            forecast = _empirical(shape, [r["label"] for r in used])
            try:
                loss = mean([score(shape, forecast, r["label"]) for r in development])
            except (ValueError, ArithmeticError) as exc:
                raise CandidateUnavailable("DEVELOPMENT_SCORE_INVALID", len(selections)+1) from exc
            selections.append((loss, width, used, forecast))
        chosen = min(selections, key=lambda entry: (entry[0], entry[1]))
        return _snapshot(candidate, chosen[2], development,
                         {"selected_recent_size": chosen[1], "metric": primary_metric(shape),
                          "development_losses": [{"size": x[1], "loss": x[0]} for x in selections],
                          "no_refit_on_development": True}, len(selections), shape, chosen[3])
    if shape["kind"] != "binary":
        raise CandidateUnavailable("UNSUPPORTED_TARGET_KIND")
    start = train[0]["target"]["origin"]
    def x(t):
        return [(timestamp(t) - timestamp(start)).total_seconds() / 86400]
    try:
        fit = fit_logistic([x(r["target"]["origin"]) for r in train], labels)
        p = fit.predict(x(current["origin"]))
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise CandidateUnavailable("NATIVE_LOGISTIC_FIT_OR_PREDICT_FAILED", 1) from exc
    return _snapshot(candidate, train, [], {"time_origin": start, "model": asdict(fit)},
                     1, shape, distribution(shape, {"kind": "binary", "p": p}))
