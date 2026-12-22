"""G03 analytic probability and proper scoring primitives (stdlib only)."""
import math
from fractions import Fraction

# Protect exact overlap output size and unbounded integer combinatorics.
MAX_POPULATION = 10_000
NORMALIZATION_TOLERANCE = 1e-12


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _finite(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be finite numeric")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} outside finite float range") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _probability(value):
    result = _finite(value, "probability")
    if not 0 <= result <= 1:
        raise ValueError("probability outside [0, 1]")
    return result


def choose_count(n, k):
    """Number of unordered k-subsets; exact integer, including C(0,0)=1."""
    _integer(n, "n", 0, MAX_POPULATION)
    _integer(k, "k", 0, n)
    return math.comb(n, k)


def subset_marginal(n, k):
    """P(a given item is drawn) under the uniform k-of-n null."""
    _integer(n, "n", 1, MAX_POPULATION)
    _integer(k, "k", 0, n)
    return Fraction(k, n)


def overlap_pmf(n, k):
    """Exact P(overlap=j), j=0..k, for two independent uniform k-subsets."""
    _integer(n, "n", 1, MAX_POPULATION)
    _integer(k, "k", 0, n)
    denominator = choose_count(n, k)
    return tuple(
        Fraction(math.comb(k, j) * math.comb(n - k, k - j), denominator)
        if k - j <= n - k else Fraction(0)
        for j in range(k + 1)
    )


def _sequence(values, name):
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError(f"{name} must be a nonempty list or tuple")
    return values


def _paired(predictions, outcomes):
    predictions = _sequence(predictions, "predictions")
    outcomes = _sequence(outcomes, "outcomes")
    if len(predictions) != len(outcomes):
        raise ValueError("prediction and outcome lengths differ")
    return zip(predictions, outcomes)


def binary_brier(predictions, outcomes):
    """Mean squared probability error for exact integer labels 0 or 1."""
    terms = [(_probability(p) - _integer(y, "outcome", 0, 1)) ** 2
             for p, y in _paired(predictions, outcomes)]
    return math.fsum(terms) / len(terms)


def multiclass_brier(predictions, outcomes):
    """Mean of the SUM of squared class errors; labels are class indices."""
    n_classes = None
    terms = []
    for row, y in _paired(predictions, outcomes):
        row = _sequence(row, "class probabilities")
        if n_classes is None:
            n_classes = len(row)
            if n_classes < 2:
                raise ValueError("at least two classes required")
        if len(row) != n_classes:
            raise ValueError("inconsistent class count")
        probabilities = tuple(_probability(p) for p in row)
        if not math.isclose(math.fsum(probabilities), 1.0,
                            rel_tol=0.0, abs_tol=NORMALIZATION_TOLERANCE):
            raise ValueError("class probabilities must sum to one")
        _integer(y, "class index", 0, n_classes - 1)
        terms.append(math.fsum((p - (c == y)) ** 2
                               for c, p in enumerate(probabilities)))
    return math.fsum(terms) / len(terms)


def binary_log_loss(predictions, outcomes, *, epsilon):
    """Mean natural-log loss; clip each p to [epsilon, 1-epsilon]."""
    epsilon = _finite(epsilon, "epsilon")
    if not 0 < epsilon < 0.5 or 1.0 - epsilon == 1.0:
        raise ValueError("epsilon must give representable bounds inside (0,1)")
    terms = []
    for p, y in _paired(predictions, outcomes):
        p = min(max(_probability(p), epsilon), 1.0 - epsilon)
        _integer(y, "outcome", 0, 1)
        terms.append(-math.log(p) if y else -math.log1p(-p))
    return math.fsum(terms) / len(terms)


def brier_skill(candidate_loss, baseline_loss):
    """Relative Brier loss improvement: 1-candidate/baseline; lower loss wins."""
    candidate_loss = _finite(candidate_loss, "candidate loss")
    baseline_loss = _finite(baseline_loss, "baseline loss")
    if candidate_loss < 0 or baseline_loss <= 0:
        raise ValueError("candidate loss nonnegative; baseline loss positive")
    return _finite(1.0 - candidate_loss / baseline_loss, "Brier skill")


def _quantile_number(value, name):
    number = _finite(value, name)
    if type(value) is int and number != value:
        raise ValueError(f"{name} must be exact binary64")
    return number


def _nonnegative_mean(terms, count, name):
    # The sum may overflow although the mean is finite (even exactly the
    # largest binary64). On overflow divide exact float ratios and round
    # only once, avoiding the rounding error of scaling each term first.
    try:
        return _finite(math.fsum(terms) / count, name)
    except OverflowError:
        try:
            total = sum(Fraction.from_float(term) for term in terms)
            return _finite(float(total / count), name)
        except OverflowError as exc:
            raise ValueError(f"{name} outside finite float range") from exc


def _difference_terms(high, low):
    difference = high - low
    # Only opposing finite signs can overflow an ordered subtraction. Retain
    # both nonnegative pieces so weighting or averaging can still be finite.
    return (difference,) if math.isfinite(difference) else (high, -low)


def quantile_forecast_metrics(predictions, outcomes, *, quantiles):
    """Score continuous forecasts at strictly ordered levels in (0, 1).

    Inputs use finite binary64 semantics; integers must be exactly
    representable, so ordering cannot be lost through integer coercion.
    Pinball loss is equally weighted across observations and levels. The
    observed fraction counts labels at or below each predicted quantile.
    The outer quantiles define an inclusive interval, with nominal mass
    equal to their level difference. These are descriptive scores, not
    a calibration decision, CRPS, or scientific acceptance.
    """
    levels = tuple(_quantile_number(q, "quantile level")
                   for q in _sequence(quantiles, "quantiles"))
    if (len(levels) < 2 or not all(0 < q < 1 for q in levels)
            or any(a >= b for a, b in zip(levels, levels[1:]))):
        raise ValueError("at least two strictly increasing levels inside (0, 1) required")
    losses = [[] for _ in levels]
    observed = [0] * len(levels)
    widths = []
    covered = count = 0
    for row, outcome in _paired(predictions, outcomes):
        row = _sequence(row, "quantile predictions")
        if len(row) != len(levels):
            raise ValueError("prediction row must match quantile levels")
        values = tuple(_quantile_number(value, "quantile prediction") for value in row)
        y = _quantile_number(outcome, "outcome")
        if any(a > b for a, b in zip(values, values[1:])):
            raise ValueError("quantile predictions must be nondecreasing")
        for j, (q, value) in enumerate(zip(levels, values)):
            observed[j] += y <= value
            if y >= value:
                weight, high, low = q, y, value
            else:
                weight, high, low = 1 - q, value, y
            losses[j].extend(weight * term
                             for term in _difference_terms(high, low))
        covered += values[0] <= y <= values[-1]
        widths.extend(_difference_terms(values[-1], values[0]))
        count += 1
    by_level = tuple(_nonnegative_mean(terms, count, "pinball loss")
                     for terms in losses)
    return {"count": count, "quantiles": levels,
            "mean_pinball": _nonnegative_mean(by_level, len(levels), "mean pinball"),
            "by_quantile_pinball": by_level,
            "quantile_observed": tuple(n / count for n in observed),
            "outer_interval_coverage": covered / count,
            "outer_interval_mean_width": _nonnegative_mean(widths, count, "interval width"),
            "outer_interval_nominal_mass": levels[-1] - levels[0]}
