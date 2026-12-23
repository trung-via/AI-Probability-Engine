"""Exploratory k-of-n randomness diagnostics, not predictions or wagering advice.

Public labels are integers 1..n (as in the Mega 6/45 bundle); only the
internal uniform simulator uses 0..n-1. Draw order is chronological.
"""
from fractions import Fraction
from itertools import islice
import math
import random

from .mathematics import _integer, holm_bonferroni, overlap_pmf
from .simulation import MAX_SAMPLES, MAX_SEED, MAX_SUBSET_ITEMS, uniform_subset_draws

MAX_N = 1000
MAX_REPLICATES = 10_000
MAX_MC_WORK = 20_000_000
MIN_EXPECTED_OVERLAP = 5
EVIDENCE_TYPE = "EXPLORATORY_RANDOMNESS_DIAGNOSTIC"
FAMILY = ("marginal_frequency", "consecutive_overlap")


def _validated(draws, n, k):
    _integer(n, "n", 2, MAX_N)
    _integer(k, "k", 1, n - 1)
    # Refuse unordered outer containers: their iteration loses chronology.
    if isinstance(draws, (set, frozenset, dict, str, bytes)):
        raise ValueError("draws must be a chronological iterable")
    limit = min(MAX_SAMPLES, MAX_SUBSET_ITEMS // k)
    result = []
    try:
        for draw in islice(draws, limit + 1):
            if len(result) == limit:
                raise ValueError("draw history exceeds item budget")
            if isinstance(draw, (dict, str, bytes)):
                raise ValueError("invalid subset")
            row = tuple(islice(draw, k + 1))
            if (len(row) != k or
                    any(type(x) is not int or not 1 <= x <= n for x in row) or
                    len(set(row)) != k):
                raise ValueError("draw must contain k distinct integer labels in 1..n")
            result.append(frozenset(x - 1 for x in row))
    except TypeError:
        raise ValueError("invalid draw history or subset") from None
    if len(result) < 2:
        raise ValueError("at least two draws required")
    return tuple(result)


def _count(rows, n, k):
    counts = [0] * n
    overlaps = [0] * (k + 1)
    prev = None
    for draw in rows:
        for item in draw:
            counts[item] += 1
        if prev is not None:
            overlaps[len(prev.intersection(draw))] += 1
        prev = draw
    return counts, overlaps


def _frequency_score(counts, m, n, k):
    # Exact rational form; avoids floating tie mismatches in Monte Carlo.
    return Fraction(n * sum(c*c for c in counts) - (m*k)**2, m*k)


def _frequency_result(counts, m, n, k):
    raw = _frequency_score(counts, m, n, k)
    factor = Fraction(n-1, n-k)
    return {"draw_count": m, "n": n, "k": k, "counts": tuple(counts),
            "label_range": (1, n), "expected_count": m*k/n,
            "pearson": float(raw), "dependence_correction": float(factor),
            "corrected_pearson": float(raw*factor),
            "asymptotic_df": n-1}


def marginal_frequency_test(draws, *, n, k):
    """Correct Pearson's statistic for within-draw negative dependence.

    The factor (n-1)/(n-k) gives exact null mean n-1, not an exact
    finite-sample chi-square distribution. Use the battery for p-values.
    """
    rows = _validated(draws, n, k)
    counts, _ = _count(rows, n, k)
    return _frequency_result(counts, len(rows), n, k)


def _overlap_groups(pmf, pairs):
    # Ascending possible overlap bins; merge adjacent bins until expected
    # count >= 5; merge final undersized tail left. Depends only on null.
    support = [i for i, p in enumerate(pmf) if p]
    groups = []
    start = support[0]
    expected = Fraction(0)
    for j in support:
        expected += pmf[j] * pairs
        if expected >= MIN_EXPECTED_OVERLAP:
            groups.append((start, j, expected))
            start = j + 1
            expected = Fraction(0)
    if expected:
        if groups:
            lo, _, e = groups.pop()
            groups.append((lo, support[-1], e + expected))
        else:
            groups.append((start, support[-1], expected))
    return tuple(groups)


def _overlap_score(hist, groups, pairs):
    return sum((Fraction(sum(hist[lo:hi+1])**2, 1) / e
                for lo, hi, e in groups), Fraction(0)) - pairs


def _overlap_result(hist, pmf, groups, m, n, k):
    pairs = m - 1
    mean = Fraction(k*k, n)
    variance = Fraction(k*k*(n-k)**2, n*n*(n-1))
    actual_mean = Fraction(sum(i*c for i,c in enumerate(hist)), pairs)
    # Under IID uniform subsets, adjacent overlap sizes are themselves
    # jointly IID: conditional on the past the next size has fixed PMF.
    # Not generally true under alternatives; this z is descriptive only.
    z = float(actual_mean-mean)/math.sqrt(float(variance/pairs))
    return {"draw_count": m, "n": n, "k": k, "pair_count": pairs,
            "counts": tuple(hist), "null_pmf": tuple(pmf),
            "minimum_expected_count": MIN_EXPECTED_OVERLAP,
            "grouping": "ascending_adjacent_merge_then_trailing_tail_left",
            "groups": tuple({"lo": lo, "hi": hi,
                             "observed": sum(hist[lo:hi+1]),
                             "expected": float(e)} for lo,hi,e in groups),
            "grouped_pearson": float(_overlap_score(hist, groups, pairs)),
            "informative": len(groups) > 1,
            "null_mean": float(mean), "observed_mean": float(actual_mean),
            "null_variance": float(variance), "standardized_mean": z}


def consecutive_overlap_test(draws, *, n, k):
    """Consecutive overlap histogram vs exact hypergeometric null.

    A single remaining group gives a zero, uninformative statistic;
    the standardized mean is descriptive and is not a third family test.
    """
    rows = _validated(draws, n, k)
    _, hist = _count(rows, n, k)
    pmf = overlap_pmf(n, k)
    groups = _overlap_groups(pmf, len(rows)-1)
    return _overlap_result(hist, pmf, groups, len(rows), n, k)


def subset_randomness_battery(draws, *, n, k, replicates=1000, seed):
    """Two fixed upper-tail statistics, whole-history Monte Carlo, Holm .05.

    Plus-one p-values count ties as exceedances. Null histories are
    independent uniform subsets; no assumption of independent item counts.
    No rejection does not prove fairness or future predictive advantage.
    """
    replicates = _integer(replicates, "replicates", 1, MAX_REPLICATES)
    seed = _integer(seed, "seed", 0, MAX_SEED)
    rows = _validated(draws, n, k)
    m = len(rows)
    if replicates * (m*k + n) > MAX_MC_WORK:
        raise ValueError("Monte Carlo work exceeds item budget")
    counts, hist = _count(rows, n, k)
    pmf = overlap_pmf(n, k)
    groups = _overlap_groups(pmf, m-1)
    freq = _frequency_score(counts, m, n, k)
    overlap = _overlap_score(hist, groups, m-1)
    exceed = [0, 0]
    seeds = random.Random(seed)
    for _ in range(replicates):
        simulated = uniform_subset_draws(n, k, m, seed=seeds.getrandbits(64))
        sc, sh = _count((frozenset(row) for row in simulated), n, k)
        exceed[0] += _frequency_score(sc, m, n, k) >= freq
        exceed[1] += _overlap_score(sh, groups, m-1) >= overlap
    p = tuple((e + 1)/(replicates + 1) for e in exceed)
    adjusted = holm_bonferroni(p)
    return {"evidence_type": EVIDENCE_TYPE, "formal_gate_advanced": False,
            "null": "IID_UNIFORM_UNORDERED_K_SUBSETS",
            "family": FAMILY, "alpha": 0.05, "replicates": replicates, "seed": seed,
            "marginal_frequency": _frequency_result(counts, m, n, k),
            "consecutive_overlap": _overlap_result(hist, pmf, groups, m, n, k),
            "exceedances": tuple(exceed), "p_values": p, **adjusted}
