"""G03 analytic probability and proper scoring primitives (stdlib only)."""
import math
import sys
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


def weighted_interval_score(predictions, outcomes, *, quantiles):
    """Mean proper WIS for symmetric central intervals and median (lower better).

    Bracher et al. (2021), doi:10.1371/journal.pcbi.1008618, Eq. (4):
    WIS = twice the mean pinball loss over the supplied 2*K+1 levels.
    Equivalently each central interval contributes alpha/2 times its
    Winkler interval score, and the median contributes half its absolute
    error, divided by K+1/2. This is not the unweighted interval score
    or the full-distribution CRPS.

    Require at least one central pair plus the median, strictly increasing
    levels, and upper == 1.0 - lower in binary64 (e.g. 0.1/0.9).
    Evaluate the supplied binary64 level weights, preserving the existing
    pinball convention even when their exact real sum differs from one
    by rounding. Predictions may tie but not cross. Return a finite
    scalar mean; overflow of an intermediate sum or interval width alone
    is not grounds for rejecting a representable WIS. If a nonzero
    weighted term or the final mean enters the subnormal range, recompute
    from exact input ratios and round once to avoid premature underflow.
    """
    levels = tuple(_quantile_number(q, "quantile level")
                   for q in _sequence(quantiles, "quantiles"))
    pairs = len(levels) // 2
    if (len(levels) < 3 or len(levels) % 2 == 0
            or not all(0 < q < 1 for q in levels)
            or any(a >= b for a, b in zip(levels, levels[1:]))
            or levels[pairs] != 0.5
            or any(levels[-1 - i] != 1.0 - levels[i] for i in range(pairs))):
        raise ValueError("symmetric central quantile pairs and median required")
    terms = []
    subnormal_term = False
    min_normal = float.fromhex("0x1.0p-1022")
    count = 0
    for row, outcome in _paired(predictions, outcomes):
        row = _sequence(row, "quantile predictions")
        if len(row) != len(levels):
            raise ValueError("prediction row must match quantile levels")
        values = tuple(_quantile_number(value, "quantile prediction") for value in row)
        y = _quantile_number(outcome, "outcome")
        if any(a > b for a, b in zip(values, values[1:])):
            raise ValueError("quantile predictions must be nondecreasing")
        for q, value in zip(levels, values):
            if y >= value:
                weight, high, low = q, y, value
            else:
                weight, high, low = 1 - q, value, y
            for difference in _difference_terms(high, low):
                term = weight * difference
                subnormal_term |= difference != 0 and term < min_normal
                terms.append(term)
        count += 1
    # Divide by half the number of quantile losses directly. A Fraction
    # denominator preserves exact division in _nonnegative_mean's fallback.
    denominator = Fraction(count * len(levels), 2)
    if not subnormal_term:
        score = _nonnegative_mean(terms, denominator, "weighted interval score")
        if score >= min_normal or not any(terms):
            return score

    # All input rows have already been validated. Revisit only on a rare
    # underflow-sensitive path; using exact products and differences avoids
    # both early subnormal rounding and cancellation in extreme subtraction.
    total = Fraction(0)
    exact_levels = tuple(Fraction.from_float(q) for q in levels)
    for row, outcome in _paired(predictions, outcomes):
        y = Fraction.from_float(_quantile_number(outcome, "outcome"))
        for q, value in zip(exact_levels, row):
            value = Fraction.from_float(_quantile_number(value, "quantile prediction"))
            total += q * (y - value) if y >= value else (1 - q) * (value - y)
    try:
        return _finite(float(total / denominator), "weighted interval score")
    except OverflowError as exc:
        raise ValueError("weighted interval score outside finite float range") from exc


_MAX_EVALUATOR_ROWS = 100_000
_MAX_BOOTSTRAP_WORK = 20_000_000
_MAX_BOOTSTRAP_REPLICATES = 10_000


def _energy_near_limit(vectors, outcome):
    """Resolve rounding near binary64 overflow with exact coordinate units.

    Every finite binary64 is an integer multiple of 2**-1074. For d=1,
    a sorted prefix formula gives the exact pairwise sum in O(m log m).
    Otherwise integer square roots give outward bounds on each distance.
    Only if rounding is ambiguous, refine first by 128 bits, then by
    2304 bits to distinguish corrections involving even the smallest
    subnormal coordinate against the largest finite coordinate. This is
    a bounded numerical refinement, not an exact algebraic solver for
    arbitrary sums of radicals. Reject an unresolved boundary explicitly.
    """
    def units(value):
        numerator, denominator = value.as_integer_ratio()
        return numerator << (1074 - (denominator.bit_length() - 1))

    points = [tuple(map(units, row)) for row in vectors]
    target = tuple(map(units, outcome))
    m = len(points)

    def rounded(total, bits):
        try:
            return float(Fraction(total, (m * m) << (1074 + bits)))
        except OverflowError:
            return math.inf

    if len(target) == 1:
        ordered = sorted(row[0] for row in points)
        radial = sum(abs(x - target[0]) for x in ordered)
        pair = sum((2*i - m + 1) * x for i, x in enumerate(ordered))
        result = rounded(m * radial - pair, 0)
        if math.isfinite(result):
            return result
        raise ValueError("energy score outside finite float range")

    # Bound m*sum(radial) - sum(pair) before dividing by m**2.
    for bits in (0, 128, 2304):
        def distance_interval(left, right):
            square = sum((a - b)**2 for a, b in zip(left, right)) << (2*bits)
            lower = math.isqrt(square)
            return lower, lower + (lower*lower != square)

        low = high = 0
        for j, right in enumerate(points):
            lo, hi = distance_interval(right, target)
            low += m * lo
            high += m * hi
            for i in range(j):
                lo, hi = distance_interval(points[i], right)
                low -= hi
                high -= lo
        lower, upper = rounded(low, bits), rounded(high, bits)
        if lower == upper:
            if math.isfinite(lower):
                return lower
            raise ValueError("energy score outside finite float range")
    raise ValueError("energy score finite float range boundary unresolved")


def empirical_energy_score(ensemble, outcome):
    """Lower-is-better energy score (beta=1) of an equal-weight empirical law.

    For m vectors, ES = mean_i ||x_i-y|| - sum_{i<j} ||x_i-x_j|| / m**2,
    using Euclidean distance and including the diagonal zero distances of
    the empirical law (not a fair-score correction). Duplicates retain
    their mass; m=1 is Euclidean point error and d=1 is empirical CRPS.
    Coordinate units, scaling and scenario provenance belong to the caller.
    Inputs are finite, aligned exact binary64 values; no model is promoted.

    Reuse the evaluator input and numerical-work bounds for the O(m^2*d)
    calculation, without allocating a distance matrix. Score in a common
    power-of-two scale based on coordinate *spans*, not absolute positions:
    a large common coordinate must not erase a small varying coordinate.
    Subtract finite differences before scaling; when subtraction overflows,
    scale the opposite-sign operands first. The nonnegative triangle
    decomposition avoids subtracting large nearly equal means. Clamp only
    pairwise triangle roundoff, then restore units. Near the overflow
    boundary, exact coordinate units independently resolve the rounding.
    """
    ensemble = _sequence(ensemble, "ensemble")
    outcome = _sequence(outcome, "outcome")
    m, dimension = len(ensemble), len(outcome)
    _integer((m + 1) * dimension, "energy input coordinates", 1,
             _MAX_EVALUATOR_ROWS)
    _integer(dimension * (m * (m + 1) // 2), "energy pairwise work", 1,
             _MAX_BOOTSTRAP_WORK)
    y = tuple(_quantile_number(v, "energy outcome coordinate") for v in outcome)
    vectors = []
    for member in ensemble:
        member = _sequence(member, "ensemble member")
        if len(member) != dimension:
            raise ValueError("ensemble member dimension differs from outcome")
        vectors.append(tuple(_quantile_number(v, "energy ensemble coordinate")
                             for v in member))

    span = max(max(column) - min(column) for column in zip(y, *vectors))
    if span == 0:
        return 0.0
    # All finite binary64 coordinates have spans below 2**1025.
    exponent = math.frexp(span)[1] if math.isfinite(span) else 1025

    def distance(left, right):
        def scaled_differences():
            for a, b in zip(left, right):
                difference = a - b
                if math.isfinite(difference):
                    yield math.ldexp(difference, -exponent)
                else:
                    yield math.ldexp(a, -exponent) - math.ldexp(b, -exponent)
        return math.hypot(*scaled_differences())

    radial = [distance(x, y) for x in vectors]

    def triangle_terms():
        yield from radial
        for j, right in enumerate(vectors):
            for i in range(j):
                # ||x_i-y|| + ||x_j-y|| - ||x_i-x_j|| >= 0.
                yield max(0.0, math.fsum((radial[i], radial[j],
                                          -distance(vectors[i], right))))

    # sum_i radial_i + sum_{i<j}(radial_i+radial_j-d_ij)
    # equals m*sum_i radial_i - sum_{i<j} d_ij, before division by m^2.
    scaled = math.fsum(triangle_terms()) / (m * m)
    # A generous relative band covers accumulated binary64 norm/subtraction
    # uncertainty at the upper boundary; ordinary scores never pay for exact
    # integer distances. For an ensemble ES >= 0.5*mean(radial), so this
    # band need not grow with the number of accumulated terms.
    if exponent >= 1000:
        boundary = math.ldexp(sys.float_info.max, -exponent)
        if scaled >= boundary * (1.0 - 2.0**-40):
            return _energy_near_limit(vectors, y)
    try:
        return _finite(math.ldexp(scaled, exponent), "energy score")
    except OverflowError:
        return _energy_near_limit(vectors, y)


def empirical_crps(ensemble, outcome, *, upper_threshold=None):
    """Lower-is-better scalar CRPS of an equal-weight empirical law.

    Duplicates retain multiplicity. With upper_threshold supplied, score
    max(x, threshold) against max(y, threshold) (upper tail-weighted CRPS).
    Choose the threshold ex ante; never filter dates by realized outcomes.
    This score targets the transformed law, not the entire original law.
    All coordinates and the optional threshold must be finite exact
    binary64 values. Reuse the evaluator row limit for m+1 values.

    Exact binary64 integer units and the sorted unordered-pair identity
    give O(m log m) work and O(m) storage, with only one final rounding.
    No ensemble mutation, fair-score adjustment or forecast-model change.
    """
    ensemble = _sequence(ensemble, "ensemble")
    m = len(ensemble)
    _integer(m + 1, "CRPS input rows", 2, _MAX_EVALUATOR_ROWS)
    y = _quantile_number(outcome, "CRPS outcome")
    threshold = (None if upper_threshold is None else
                 _quantile_number(upper_threshold, "CRPS upper threshold"))

    def units(value):
        # All finite binary64 numbers are multiples of 2**-1074.
        numerator, denominator = value.as_integer_ratio()
        return numerator << (1074 - (denominator.bit_length() - 1))

    def coordinate(value):
        value = _quantile_number(value, "CRPS ensemble member")
        return units(value if threshold is None else max(value, threshold))

    values = sorted(coordinate(value) for value in ensemble)
    target = units(y if threshold is None else max(y, threshold))
    radial = sum(abs(value - target) for value in values)
    # Sum_{i<j} |x_i-x_j| = sum_i (2*i-m+1)*x_i for sorted x.
    pairs = sum((2*i - m + 1) * value for i, value in enumerate(values))
    exact = Fraction(m * radial - pairs, (m*m) << 1074)
    try:
        return _finite(float(exact), "CRPS")
    except OverflowError as exc:
        raise ValueError("CRPS outside finite float range") from exc


def pooled_empirical_quantiles(local, donors, *, quantiles):
    """Optional 50:50 empirical residual pool, with type-7 interpolation.

    Given n local values and K equally long donor series, the virtual
    sorted multiset contains K copies of each local value and one copy
    of every donor value (2*n*K total). Donor identity, scale and
    calibration are the caller's responsibility. Duplicate values and
    donor series retain their multiplicity; this is not an inverse ECDF.

    Return one finite binary64 value per level in [0, 1], in input order.
    Ordinary ranks and interpolation use binary64 arithmetic. An overflow
    in interpolation uses the exact convex combination at the computed
    binary64 fraction; zero outputs are canonical positive zero.
    Actual input values and level counts are bounded by the existing
    evaluator row limit; the repeated local sample is never allocated.
    """
    local = _sequence(local, "local residuals")
    donors = _sequence(donors, "donor residuals")
    quantiles = _sequence(quantiles, "quantiles")
    n, k = len(local), len(donors)
    _integer(n * (k + 1), "residual count", 1, _MAX_EVALUATOR_ROWS)
    _integer(len(quantiles), "quantile count", 1, _MAX_EVALUATOR_ROWS)
    for donor in donors:
        if len(_sequence(donor, "donor series")) != n:
            raise ValueError("donor series length differs from local residuals")
    levels = tuple(_quantile_number(q, "quantile level") for q in quantiles)
    if not all(0 <= q <= 1 for q in levels):
        raise ValueError("quantile levels must be inside [0, 1]")

    own = sorted(_quantile_number(v, "local residual") for v in local)
    peer = sorted(_quantile_number(v, "donor residual")
                  for donor in donors for v in donor)
    last = 2 * n * k - 1
    positions = tuple(last * q for q in levels)
    # Sorted requested ranks can share one weighted traversal. Keep only
    # actual samples and requested rank values, never own * k.
    ranks = sorted({rank for p in positions for rank in (int(p), math.ceil(p))})
    values = {}
    i = j = end = 0
    for rank in ranks:
        while end <= rank:
            if i < n and (j == len(peer) or own[i] <= peer[j]):
                value = own[i]
                i += 1
                end += k
            else:
                value = peer[j]
                j += 1
                end += 1
        values[rank] = value

    result = []
    for p in positions:
        low = int(p)
        lo = values[low]
        fraction = p - low
        if not fraction:
            value = lo
        else:
            hi = values[low + 1]
            value = lo + fraction * (hi - lo)
            if not math.isfinite(value):
                weight = Fraction.from_float(fraction)
                value = float((1 - weight) * Fraction.from_float(lo)
                              + weight * Fraction.from_float(hi))
        result.append(0.0 if value == 0 else value)
    return tuple(result)



def weighted_empirical_quantiles(local, donors, *, quantiles, local_weight,
                                 preserve_local_median=False):
    """Opt-in type-7 quantiles over a minimally replicated empirical pool.

    Convert the finite binary64 local_weight, strictly between 0 and 1,
    to its exact rational value. Every donor gets equal total mass; values
    within each series get equal mass. The smallest common denominator
    of the per-observation masses defines virtual integer multiplicities.
    General ranks use exact dyadic level positions; no copies are allocated.
    The uncentered equal-length 50:50 special case delegates the legacy
    implementation, preserving its binary64 interpolation convention.

    With preserve_local_median, subtract each series' exact median before
    pooling, then translate the pool's exact median to the local median.
    Exact translation is invariant to donor shifts that preserve the
    represented differences; rounded input shifts may change the shape.
    Round only the final general-case result; reject values beyond the
    finite binary64 range. Input level order is retained, zero is positive.
    Caller owns residual provenance and scale; no default model is changed.
    """
    local = _sequence(local, "local residuals")
    donors = _sequence(donors, "donor residuals")
    quantiles = _sequence(quantiles, "quantiles")
    if type(preserve_local_median) is not bool:
        raise ValueError("preserve_local_median must be bool")
    weight = _quantile_number(local_weight, "local weight")
    if not 0 < weight < 1:
        raise ValueError("local weight must be strictly between zero and one")
    n = _integer(len(local), "local residual count", 1, _MAX_EVALUATOR_ROWS)
    k = _integer(len(donors), "donor count", 1, _MAX_EVALUATOR_ROWS)
    sizes = tuple(_integer(len(_sequence(d, "donor series")),
                           "donor residual count", 1, _MAX_EVALUATOR_ROWS)
                  for d in donors)
    _integer(n + sum(sizes), "residual count", 1, _MAX_EVALUATOR_ROWS)
    _integer(len(quantiles), "quantile count", 1, _MAX_EVALUATOR_ROWS)
    levels = tuple(_quantile_number(q, "quantile level") for q in quantiles)
    if not all(0 <= q <= 1 for q in levels):
        raise ValueError("quantile levels must be inside [0, 1]")
    if not preserve_local_median and weight == 0.5 and all(s == n for s in sizes):
        return pooled_empirical_quantiles(local, donors, quantiles=levels)

    def series(values):
        return tuple(Fraction.from_float(_quantile_number(v, "residual"))
                     for v in values)

    def median(values):
        values = sorted(values)
        mid = len(values) // 2
        return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2

    own = series(local)
    peers = tuple(series(donor) for donor in donors)
    own_mass = Fraction.from_float(weight) / n
    peer_masses = tuple((1 - Fraction.from_float(weight)) / (k * s) for s in sizes)
    total = math.lcm(own_mass.denominator, *(m.denominator for m in peer_masses))

    def points(values, mass):
        multiplicity = mass.numerator * (total // mass.denominator)
        center = median(values) if preserve_local_median else 0
        return ((v - center, multiplicity) for v in values)

    samples = list(points(own, own_mass))
    for peer, mass in zip(peers, peer_masses):
        samples.extend(points(peer, mass))
    samples.sort()
    requested = levels + (0.5,) if preserve_local_median else levels
    positions = []
    for q in requested:
        numerator, denominator = q.as_integer_ratio()
        rank, remainder = divmod((total - 1) * numerator, denominator)
        positions.append((rank, rank + bool(remainder), remainder, denominator))
    ranks = sorted({rank for lo, hi, _, _ in positions for rank in (lo, hi)})
    values = {}
    index = end = 0
    for rank in ranks:
        while end <= rank:
            value, count = samples[index]
            index += 1
            end += count
        values[rank] = value
    result = [values[lo] + Fraction(r, d) * (values[hi] - values[lo])
              for lo, hi, r, d in positions]
    if preserve_local_median:
        offset = median(own) - result.pop()
    else:
        offset = 0
    limit = Fraction.from_float(float.fromhex("0x1.fffffffffffffp+1023"))
    output = []
    for value in result:
        shifted = value + offset
        if abs(shifted) > limit:
            raise ValueError("anchored quantile exceeds finite binary64 range")
        rounded = float(shifted)
        output.append(0.0 if rounded == 0 else rounded)
    return tuple(output)

def _percentile_interval(values):
    """Central 95% equal-tail interval, linear interpolation of order statistics."""
    values = sorted(values)

    def percentile(q):
        i, weight = divmod((len(values) - 1) * q, 40)
        if not weight:
            return values[i]
        lo, hi = values[i:i + 2]
        return ((40 - weight) * lo + weight * hi) / 40

    return percentile(1), percentile(39)


def paired_block_bootstrap(candidate_losses, baseline_losses, *, block_length,
                           replicates=2000, seed, groups=None, method="circular"):
    """Paired circular moving-block percentile interval on ordered proper losses.

    Without groups, a position is a single observation. Otherwise each
    position is a complete ISO-date group; dates must be nondecreasing and
    each draw retains all rows, weighting by observations, not group means.
    In the default circular method blocks wrap and the last draw is truncated
    to the original position count. The opt-in partition method resamples
    consecutive fixed chunks with replacement, retaining a short last chunk
    as-is; the total rows drawn may vary. Difference is candidate minus baseline; negative is better.
    Point relative skill is undefined at zero point baseline; if any draw
    has zero baseline, its relative interval is undefined (no dropped draws).
    Losses use finite binary64 semantics, with only exactly representable
    integers accepted. Group totals sum exact dyadic ratios, so cancellation
    is preserved through percentile interpolation; rounding is at output.
    Returns descriptive uncertainty, not an independence or acceptance claim.
    """
    from datetime import date
    from random import Random

    if type(method) is not str or method not in {"circular", "partition"}:
        raise ValueError("unsupported bootstrap method")
    _integer(seed, "seed", 0, 2**64 - 1)
    _integer(replicates, "replicates", 2, _MAX_BOOTSTRAP_REPLICATES)
    pairs = _paired(candidate_losses, baseline_losses)
    n = _integer(len(candidate_losses), "observations", 2, _MAX_EVALUATOR_ROWS)
    if groups is None:
        stops = range(1, n + 1)
    else:
        labels = _sequence(groups, "groups")
        if len(labels) != n:
            raise ValueError("group length differs from losses")
        stops = []
        previous = None
        for i, label in enumerate(labels):
            if type(label) is not str or date.fromisoformat(label).isoformat() != label:
                raise ValueError("groups must be canonical ISO dates")
            if previous is not None:
                if label < previous:
                    raise ValueError("groups must be chronologically ordered and contiguous")
                if label != previous:
                    stops.append(i)
            previous = label
        stops.append(n)
    positions = len(stops)
    _integer(block_length, "block length", 1, positions // 2)
    draws = (positions + block_length - 1) // block_length
    max_positions = positions if method == "circular" else draws * block_length
    if max_positions * replicates > _MAX_BOOTSTRAP_WORK:
        raise ValueError("bootstrap work limit exceeded")

    ratios = []
    adverse = exponent = 0
    for raw_c, raw_b in pairs:
        c, b = _quantile_number(raw_c, "candidate loss"), _quantile_number(raw_b, "baseline loss")
        if c < 0 or b < 0:
            raise ValueError("losses must be nonnegative")
        cn, cd = c.as_integer_ratio()
        bn, bd = b.as_integer_ratio()
        cp, bp = cd.bit_length() - 1, bd.bit_length() - 1
        exponent = max(exponent, cp, bp)
        adverse += c > b
        ratios.append((cn, cp, bn, bp))

    # Binary64 denominators are powers of two. One common denominator
    # leaves only integer sums in the block/draw hot path.
    scale = 1 << exponent
    blocks = []
    start = 0
    for end in stops:
        diff = baseline = 0
        for i in range(start, end):
            cn, cp, bn, bp = ratios[i]
            b = bn << (exponent - bp)
            diff += (cn << (exponent - cp)) - b
            baseline += b
        blocks.append((end - start, diff, baseline))
        start = end

    def measure(sample):
        count = diff = baseline = 0
        for group_count, group_diff, group_baseline in sample:
            count += group_count
            diff += group_diff
            baseline += group_baseline
        return count, diff, baseline

    def output(value, name):
        try:
            result = _finite(float(value), name)
        except OverflowError as exc:
            raise ValueError(f"{name} outside finite float range") from exc
        return 0.0 if result == 0 else result

    point_count, point_diff_total, point_baseline = measure(blocks)
    chunks = tuple(blocks[i:i + block_length] for i in range(0, positions, block_length)) if method == "partition" else ()
    rng = Random(seed)
    differences = []
    relative_parts = []
    zero_count = 0
    for _ in range(replicates):
        sample = []
        if chunks:
            for _ in range(draws):
                sample.extend(chunks[rng.randrange(draws)])
        else:
            for offset in range(0, positions, block_length):
                start = rng.randrange(positions)
                sample.extend(blocks[(start + j) % positions]
                              for j in range(min(block_length, positions - offset)))
        count, diff, baseline = measure(sample)
        differences.append(Fraction(diff, count * scale))
        if baseline:
            relative_parts.append((diff, baseline))
        else:
            zero_count += 1

    def interval(values, name):
        return tuple(output(endpoint, name) for endpoint in _percentile_interval(values))

    relative_draws = []
    if not zero_count:
        for diff, baseline in relative_parts:
            ratio = Fraction(-diff, baseline)
            # Reject nonrepresentable defined draws instead of clipping or
            # silently dropping them. Sort/interpolate the exact ratios.
            output(ratio, "relative improvement")
            relative_draws.append(ratio)

    return {"observations": n, "groups": positions, "block_length": block_length,
            "blocks_per_replicate": draws, "method": method,
            "replicates": replicates,
            "loss_difference": output(Fraction(point_diff_total, point_count * scale), "loss difference"),
            "loss_difference_ci95": interval(differences, "loss difference"),
            "relative_improvement": (output(Fraction(-point_diff_total, point_baseline), "relative improvement")
                                     if point_baseline else None),
            "relative_improvement_ci95": (None if zero_count else
                                          interval(relative_draws, "relative improvement")),
            "zero_baseline_replicates": zero_count, "adverse_count": adverse}


def brier_decomposition(predictions, outcomes, *, bins=10):
    """Tie-preserving equal-frequency reliability and grouped Murphy components.

    Equal predictions go to the same bin, assigned by the tied group's
    midpoint rank; empty rank bins are omitted. This can collapse bins or
    make sizes unequal. The Murphy identity describes the grouped forecast
    (each prediction replaced by its bin mean), not generally the raw Brier.
    """
    from itertools import groupby

    _integer(bins, "bins", 1, 100)
    pairs = _paired(predictions, outcomes)
    n = _integer(len(predictions), "observations", 1, _MAX_EVALUATOR_ROWS)
    rows = sorted((_probability(p), _integer(y, "outcome", 0, 1)) for p, y in pairs)
    by_rank = [[] for _ in range(bins)]
    offset = 0
    for _, items in groupby(rows, key=lambda row: row[0]):
        tied = list(items)
        end = offset + len(tied)
        by_rank[(offset + end) * bins // (2 * n)].extend(tied)
        offset = end

    overall = sum(y for _, y in rows) / n
    reliability_terms, resolution_terms, ece_terms, grouped_terms = [], [], [], []
    details = []
    for items in by_rank:
        if not items:
            continue
        count = len(items)
        weight = count / n
        mean_p = math.fsum(p for p, _ in items) / count
        hits = sum(y for _, y in items)
        rate = hits / count
        gap = abs(mean_p - rate)
        details.append({"count": count, "mean_prediction": mean_p, "observed_rate": rate,
                        "min_prediction": items[0][0], "max_prediction": items[-1][0]})
        reliability_terms.append(weight * gap**2)
        resolution_terms.append(weight * (rate - overall)**2)
        ece_terms.append(weight * gap)
        grouped_terms.append((hits * (1 - mean_p)**2 + (count - hits) * mean_p**2) / n)
    raw = math.fsum((p - y)**2 for p, y in rows) / n
    grouped = math.fsum(grouped_terms)
    return {"observations": n, "requested_bins": bins, "effective_bins": len(details),
            "bins": tuple(details), "ece": math.fsum(ece_terms),
            "mce": max(abs(row["mean_prediction"] - row["observed_rate"]) for row in details),
            "small_sample_warning": len(details) != bins or any(row["count"] < 100 for row in details),
            "reliability": math.fsum(reliability_terms), "resolution": math.fsum(resolution_terms),
            "uncertainty": overall * (1 - overall), "raw_brier": raw, "grouped_brier": grouped,
            "raw_minus_grouped": raw - grouped}


def holm_bonferroni(p_values, *, alpha=0.05):
    """Holm step-down adjusted probabilities and rejection flags in input order."""
    alpha = _probability(alpha)
    if not 0 < alpha < 1:
        raise ValueError("alpha must be inside (0, 1)")
    values = _sequence(p_values, "p values")
    size = _integer(len(values), "p value count", 1, _MAX_EVALUATOR_ROWS)
    ps = tuple(_probability(p) for p in values)
    adjusted = [0.0] * size
    previous = 0.0
    for rank, i in enumerate(sorted(range(size), key=ps.__getitem__)):
        previous = max(previous, min(1.0, (size - rank) * ps[i]))
        adjusted[i] = previous
    return {"adjusted_p_values": tuple(adjusted), "reject": tuple(p <= alpha for p in adjusted)}


def wilson_interval(successes, n):
    """Two-sided 95% Wilson score interval for exact integer binomial counts."""
    _integer(n, "observations", 1, 2**53 - 1)
    _integer(successes, "successes", 0, n)
    z = 1.959963984540054
    p = successes / n
    correction = z * z / n
    denom = 1 + correction
    center = (p + correction / 2) / denom
    half = z * math.sqrt((p * (1 - p) + correction / 4) / n) / denom
    return (0.0 if successes == 0 else max(0.0, center - half),
            1.0 if successes == n else min(1.0, center + half))
