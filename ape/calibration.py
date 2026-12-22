"""Fixed-width binary calibration on the designated calibration fold only."""
from dataclasses import dataclass

from .core import fingerprint
from .mathematics import _integer, _probability, binary_brier, binary_log_loss
from .validation import Split, _indexed


def _rows(split, observations):
    if type(split) is not Split:
        raise ValueError("validated Split required")
    observations = tuple(observations)
    ids = tuple(s.sample_id for s in split.calibration)
    p = _indexed(((i, p) for i, p, _ in observations), ids, labels=False)
    y = _indexed(((i, y) for i, _, y in observations), ids, labels=True)
    return tuple((i, v, target) for (i, v), (_, target) in zip(p, y))


def _bin(p, bins):
    return min(int(p * bins), bins - 1)


@dataclass(frozen=True, slots=True)
class BinaryCalibrator:
    split_digest: str
    fit_digest: str
    bin_counts: tuple
    bin_positive_counts: tuple
    bin_rates: tuple

    def predict(self, probability):
        return self.bin_rates[_bin(_probability(probability), len(self.bin_rates))]


def fit_calibrator(split, observations, *, bins=10):
    """Fit on all and only calibration IDs.

    Beta(1,1) smoothing for occupied bins and global smoothed rate for empty
    bins. No automatic tuning, uncertainty bounds or holdout inputs.
    """
    _integer(bins, "bins", 1, 100)
    rows = _rows(split, observations)
    counts, positives = [0] * bins, [0] * bins
    for _, p, y in rows:
        b = _bin(p, bins)
        counts[b] += 1
        positives[b] += y
    fallback = (sum(positives) + 1) / (len(rows) + 2)
    rates = tuple((y + 1) / (n + 2) if n else fallback for n, y in zip(counts, positives))
    return BinaryCalibrator(split.digest, fingerprint(rows), tuple(counts), tuple(positives), rates)


def calibration_diagnostics(split, observations, model, *, epsilon):
    """In-sample calibration diagnostics; NOT out-of-sample evidence."""
    rows = _rows(split, observations)
    if type(model) is not BinaryCalibrator or model.split_digest != split.digest or model.fit_digest != fingerprint(rows):
        raise ValueError("calibration fingerprint mismatch")
    if model != fit_calibrator(split, rows, bins=len(model.bin_rates)):
        raise ValueError("calibration model mismatch")
    predicted = [p for _, p, _ in rows]
    outcomes = [y for _, _, y in rows]
    fitted = [model.predict(p) for p in predicted]
    return {"count": len(rows), "raw_brier": binary_brier(predicted, outcomes),
            "calibrated_brier": binary_brier(fitted, outcomes),
            "raw_log_loss": binary_log_loss(predicted, outcomes, epsilon=epsilon),
            "calibrated_log_loss": binary_log_loss(fitted, outcomes, epsilon=epsilon),
            "bin_counts": model.bin_counts, "bin_positive_counts": model.bin_positive_counts,
            "bin_rates": model.bin_rates, "in_sample": True}


def _fold_observations(split, observations, fold, *, limit=100_000):
    """Bound intake by exact fold size, including when observations is a generator."""
    from itertools import islice

    if type(split) is not Split:
        raise ValueError("validated Split required")
    samples = getattr(split, fold)
    if not 1 <= len(samples) <= limit:
        raise ValueError("designated fold size outside bounds")
    ids = tuple(s.sample_id for s in samples)
    try:
        rows = tuple(islice(iter(observations), len(ids) + 1))
    except TypeError as exc:
        raise ValueError("expected observations") from exc
    if len(rows) != len(ids) or any(type(row) not in (tuple, list) or len(row) != 3 for row in rows):
        raise ValueError("observations must exactly match designated fold IDs")
    predicted = _indexed(((i, p) for i, p, _ in rows), ids, labels=False)
    labels = _indexed(((i, y) for i, _, y in rows), ids, labels=True)
    return tuple((i, 0. if p == 0 else p, y) for (i, p), (_, y) in zip(predicted, labels))


@dataclass(frozen=True, slots=True)
class MonotoneCalibrator:
    """Local descriptive model; its digest is consistency, not authentication."""
    method: str
    split_digest: str
    fit_digest: str
    calibration_ids: tuple
    parameters: tuple
    model_digest: str

    def __post_init__(self):
        _verify_monotone_content(self)

    def predict(self, probability):
        from bisect import bisect_right
        from .logistic import _sigmoid

        p = _probability(probability)
        if self.method == "isotonic":
            knots, rates = self.parameters
            return rates[max(0, bisect_right(knots, p) - 1)]
        if self.method in ("platt", "intercept_only"):
            epsilon, _, center, scale, intercept, slope = self.parameters
            return _sigmoid(intercept if slope == 0 else intercept + slope * ((_logit(p, epsilon) - center) / scale))
        raise ValueError("unknown calibration method")


def _monotone_payload(model):
    return (model.method, model.split_digest, model.fit_digest, model.calibration_ids, model.parameters)


def _monotone_model(split, rows, method, config, parameters):
    ids = tuple(i for i, _, _ in rows)
    fit = fingerprint((method, config, rows))
    body = (method, split.digest, fit, ids, parameters)
    return MonotoneCalibrator(*body, fingerprint(body))


def fit_isotonic_calibrator(split, observations):
    """Tie-weighted PAVA on exact calibration IDs, with constant endpoints.

    Predictions use the fitted rate at the greatest observed score not above
    the input, or the nearest endpoint outside the observed score range.
    """
    from itertools import groupby

    rows = _fold_observations(split, observations, "calibration")
    scores = sorted((p, y) for _, p, y in rows)
    knots = []
    pools = []
    for p, bucket in groupby(scores, key=lambda row: row[0]):
        count = positives = 0
        for _, y in bucket:
            count += 1
            positives += y
        knots.append(p)
        # Exact integer products decide whether adjacent weighted rates cross.
        pools.append((count, positives, 1))
        while len(pools) > 1 and pools[-2][1] * pools[-1][0] > pools[-1][1] * pools[-2][0]:
            right_n, right_y, right_k = pools.pop()
            left_n, left_y, left_k = pools.pop()
            pools.append((left_n + right_n, left_y + right_y, left_k + right_k))
    rates = tuple(y / count for count, y, width in pools for _ in range(width))
    return _monotone_model(split, rows, "isotonic", (), (tuple(knots), rates))


def _logit(p, epsilon):
    import math

    p = min(max(p, epsilon), 1. - epsilon)
    return math.log(p) - math.log1p(-p)


def _logit_epsilon(epsilon):
    from .mathematics import _finite

    epsilon = _finite(epsilon, "epsilon")
    if not 0 < epsilon < .5 or 1. - epsilon == 1.:
        raise ValueError("epsilon must give representable logit bounds inside (0,1)")
    return epsilon


def fit_platt_calibrator(split, observations, *, epsilon=1e-12, penalty=.02, mode="platt"):
    """Fit a monotone ridge Platt model on exact calibration IDs.

    Standardize the clipped logits on this fold using the shared logistic
    fitter. A constant predictor or a nonpositive unconstrained optimum
    yields the constrained intercept-only empirical prevalence.
    With mode="intercept_only", keep each clipped logit as a fixed offset
    and fit only an unpenalized intercept using the same Newton kernel.
    """
    import math
    from fractions import Fraction
    from .logistic import MAX_ROWS, _fit_logistic_weights, _penalty, fit_logistic

    if type(mode) is not str or mode not in {"platt", "intercept_only"}:
        raise ValueError("unsupported Platt mode")
    epsilon, penalty = _logit_epsilon(epsilon), _penalty(penalty)
    rows = _fold_observations(split, observations, "calibration", limit=MAX_ROWS)
    y = [y for _, _, y in rows]
    successes = sum(y)
    if not 0 < successes < len(y):
        raise ValueError("mixed calibration outcomes required for finite Platt intercept")
    x = [_logit(p, epsilon) for _, p, _ in rows]
    if mode == "intercept_only":
        weights, _ = _fit_logistic_weights(((1.,),) * len(y), y, penalty, offsets=x)
        return _monotone_model(split, rows, mode, (epsilon, penalty),
                               (epsilon, penalty, 0., 1., weights[0], 1.))
    # Test the slope score at the intercept-only optimum. With convex
    # objective, a nonpositive covariance is exactly the active constraint.
    covariance = sum(Fraction.from_float(v) * (len(y) * t - successes) for v, t in zip(x, y))
    if min(x) < max(x) and covariance > 0:
        fit = fit_logistic([(v,) for v in x], y, penalty=penalty)
        intercept, slope = fit.weights
        params = (epsilon, penalty, fit.center[0], fit.scale[0], intercept, slope)
        if slope > 0:
            return _monotone_model(split, rows, "platt", (epsilon, penalty), params)
    intercept = math.log(successes) - math.log(len(y) - successes)
    return _monotone_model(split, rows, "platt", (epsilon, penalty),
                           (epsilon, penalty, 0., 1., intercept, 0.))


def _verify_monotone_content(model):
    from .logistic import _penalty
    from .mathematics import _finite

    if (any(type(digest) is not str or len(digest) != 64 or
            any(ch not in "0123456789abcdef" for ch in digest)
            for digest in (model.split_digest, model.fit_digest, model.model_digest)) or
            type(model.calibration_ids) is not tuple or not model.calibration_ids or
            any(not isinstance(i, str) or not i.strip() for i in model.calibration_ids) or
            tuple(sorted(set(model.calibration_ids))) != model.calibration_ids or
            type(model.parameters) is not tuple):
        raise ValueError("invalid calibration model identity")
    params = model.parameters
    if model.method == "isotonic":
        if (len(params) != 2 or any(type(p) is not tuple for p in params) or
                not 1 <= len(params[0]) == len(params[1]) <= len(model.calibration_ids)):
            raise ValueError("invalid isotonic model")
        knots, rates = ([_probability(p) for p in values] for values in params)
        if any(a >= b for a, b in zip(knots, knots[1:])) or any(a > b for a, b in zip(rates, rates[1:])):
            raise ValueError("invalid isotonic model")
    elif model.method in ("platt", "intercept_only"):
        if len(params) != 6:
            raise ValueError("invalid Platt model")
        epsilon, penalty, center, scale, intercept, slope = (
            _finite(v, "Platt parameter") for v in params)
        _logit_epsilon(epsilon)
        _penalty(penalty)
        if (scale <= 0 or slope < 0 or (slope == 0 and (center, scale) != (0., 1.)) or
                (model.method == "intercept_only" and (center, scale, slope) != (0., 1., 1.))):
            raise ValueError("invalid Platt model")
    else:
        raise ValueError("unknown calibration method")
    if model.model_digest != fingerprint(_monotone_payload(model)):
        raise ValueError("calibration model fingerprint mismatch")


def _verify_monotone_model(split, model):
    if (type(split) is not Split or type(model) is not MonotoneCalibrator or model.split_digest != split.digest
            or model.calibration_ids != tuple(sorted(s.sample_id for s in split.calibration))):
        raise ValueError("calibration model or split mismatch")
    _verify_monotone_content(model)


def evaluate_calibration(split, observations, model, *, epsilon=1e-12, bins=10):
    """Descriptive scores using all and only the designated out-of-sample IDs.

    This does not fit on test outcomes or assert custody, scientific quality
    or blind validation. Log loss uses the supplied evaluation epsilon.
    """
    from .mathematics import brier_decomposition

    _verify_monotone_model(split, model)
    rows = _fold_observations(split, observations, "test")
    predicted = [p for _, p, _ in rows]
    labels = [y for _, _, y in rows]
    calibrated = [model.predict(p) for p in predicted]
    raw = brier_decomposition(predicted, labels, bins=bins)
    fitted = brier_decomposition(calibrated, labels, bins=bins)
    return {"count": len(rows), "split_digest": model.split_digest, "fit_digest": model.fit_digest,
            "model_digest": model.model_digest, "raw_brier": raw["raw_brier"],
            "calibrated_brier": fitted["raw_brier"],
            "raw_log_loss": binary_log_loss(predicted, labels, epsilon=epsilon),
            "calibrated_log_loss": binary_log_loss(calibrated, labels, epsilon=epsilon),
            "raw_reliability": raw, "calibrated_reliability": fitted, "in_sample": False}
