"""Exploratory k-of-n randomness diagnostics, not predictions or wagering advice.

Public labels are integers 1..n (as in the Mega 6/45 bundle); only the
internal uniform simulator uses 0..n-1. Draw order is chronological.
"""
from fractions import Fraction
from itertools import islice
import math
import hashlib
import json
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

# Opt-in composable diagnostic. The original battery and its global work
# rejection stay unchanged; chunking bounds each actual simulation call.
MAX_CHUNKS = 128
_CHUNK_KEYS = frozenset(("draws_sha256", "n", "k", "draw_count", "counts",
                         "overlap_counts", "frequency_score", "overlap_score",
                         "replicates", "seed", "stream_seed", "stream_offset",
                         "exceedances"))


def _chunk_stream(seed, offset, replicates):
    rng = random.Random(seed)
    for _ in range(offset):
        rng.getrandbits(64)
    return tuple(rng.getrandbits(64) for _ in range(replicates))


def subset_randomness_chunk(draws, *, n, k, replicates=1000, seed,
                            stream_seed=None, stream_offset=0):
    """Run a bounded piece of the same two-statistic Monte Carlo family.

    Normally each chunk uses its own seed. For exact equivalence to a single
    battery's stream, use one explicit stream_seed and disjoint offsets,
    with a distinct chunk seed (receipt identifier) for each piece. Offsets
    count histories, not calls to the nested subset generator.
    """
    replicates = _integer(replicates, "replicates", 1, MAX_REPLICATES)
    seed = _integer(seed, "seed", 0, MAX_SEED)
    stream_offset = _integer(stream_offset, "stream_offset", 0,
                             MAX_REPLICATES - replicates)
    if stream_seed is None and stream_offset:
        raise ValueError("nonzero offset requires explicit stream_seed")
    stream_seed = seed if stream_seed is None else _integer(
        stream_seed, "stream_seed", 0, MAX_SEED)
    rows = _validated(draws, n, k)
    m = len(rows)
    if replicates * (m*k + n) > MAX_MC_WORK:
        raise ValueError("Monte Carlo work exceeds item budget")
    # Canonical subset labels within chronological rows. Outer order is
    # material for the overlap test; permutations within a row are not.
    digest = hashlib.sha256(json.dumps(
        [sorted(x+1 for x in row) for row in rows],
        separators=(",", ":")).encode("ascii")).hexdigest()
    counts, hist = _count(rows, n, k)
    pmf = overlap_pmf(n, k)
    groups = _overlap_groups(pmf, m-1)
    freq = _frequency_score(counts, m, n, k)
    overlap = _overlap_score(hist, groups, m-1)
    exceed = [0, 0]
    for replicate_seed in _chunk_stream(stream_seed, stream_offset, replicates):
        simulated = uniform_subset_draws(n, k, m, seed=replicate_seed)
        sc, sh = _count((frozenset(row) for row in simulated), n, k)
        exceed[0] += _frequency_score(sc, m, n, k) >= freq
        exceed[1] += _overlap_score(sh, groups, m-1) >= overlap
    return {"draws_sha256": digest, "n": n, "k": k, "draw_count": m,
            "counts": tuple(counts), "overlap_counts": tuple(hist),
            "frequency_score": freq, "overlap_score": overlap,
            "replicates": replicates, "seed": seed, "stream_seed": stream_seed,
            "stream_offset": stream_offset, "exceedances": tuple(exceed)}


def _checked_chunk(chunk):
    if not isinstance(chunk, dict) or chunk.keys() != _CHUNK_KEYS:
        raise ValueError("invalid chunk fields")
    digest = chunk["draws_sha256"]
    if (not isinstance(digest, str) or len(digest) != 64 or
            any(c not in "0123456789abcdef" for c in digest)):
        raise ValueError("invalid draws digest")
    n = _integer(chunk["n"], "n", 2, MAX_N)
    k = _integer(chunk["k"], "k", 1, n-1)
    m = _integer(chunk["draw_count"], "draw_count", 2,
                 min(MAX_SAMPLES, MAX_SUBSET_ITEMS // k))
    r = _integer(chunk["replicates"], "replicates", 1, MAX_REPLICATES)
    _integer(chunk["seed"], "seed", 0, MAX_SEED)
    _integer(chunk["stream_seed"], "stream_seed", 0, MAX_SEED)
    _integer(chunk["stream_offset"], "stream_offset", 0, MAX_REPLICATES-r)
    if r * (m*k + n) > MAX_MC_WORK:
        raise ValueError("Monte Carlo work exceeds item budget")
    counts, hist, exceed = (chunk["counts"], chunk["overlap_counts"],
                            chunk["exceedances"])
    for values, length, upper in ((counts, n, m), (hist, k+1, m-1),
                                   (exceed, 2, r)):
        if (not isinstance(values, tuple) or len(values) != length or
                any(type(v) is not int or not 0 <= v <= upper for v in values)):
            raise ValueError("invalid chunk counts")
    pmf = overlap_pmf(n, k)
    groups = _overlap_groups(pmf, m-1)
    if (sum(counts) != m*k or sum(hist) != m-1 or
            any(h and not p for h, p in zip(hist, pmf)) or
            type(chunk["frequency_score"]) is not Fraction or
            type(chunk["overlap_score"]) is not Fraction or
            chunk["frequency_score"] != _frequency_score(counts, m, n, k) or
            chunk["overlap_score"] != _overlap_score(hist, groups, m-1)):
        raise ValueError("invalid chunk observed statistics")


def combine_randomness_chunks(chunks):
    """Combine trusted chunk outputs; no new histories are simulated.

    Exact original battery result fields. In a complete contiguous stream
    the seed is the original scalar seed. Independent seed streams return
    a tuple of seed values in that same field, explicitly not a single
    replay seed. The total trial budget remains MAX_REPLICATES. Validation
    catches inconsistent metadata and duplicate PRNG inputs, but does
    not attest computation by an untrusted producer.
    """
    if isinstance(chunks, (str, bytes, dict, set, frozenset)):
        raise ValueError("chunks must be an ordered iterable")
    try:
        pieces = tuple(islice(chunks, MAX_CHUNKS+1))
    except TypeError:
        raise ValueError("invalid chunks") from None
    if not 1 <= len(pieces) <= MAX_CHUNKS:
        raise ValueError("chunk count outside budget")
    for p in pieces:
        _checked_chunk(p)
    first = pieces[0]
    shared = ("draws_sha256", "n", "k", "draw_count", "counts",
              "overlap_counts", "frequency_score", "overlap_score")
    if any(any(p[key] != first[key] for key in shared) for p in pieces):
        raise ValueError("incompatible chunk inputs or statistics")
    if len({p["seed"] for p in pieces}) != len(pieces):
        raise ValueError("duplicate chunk seed")
    replicates = sum(p["replicates"] for p in pieces)
    _integer(replicates, "combined replicates", 1, MAX_REPLICATES)
    if len({p["stream_seed"] for p in pieces}) == 1:
        # All pieces must exactly cover the first R draws of one master
        # stream: this is what makes the scalar replay seed unambiguous.
        expected = 0
        for p in sorted(pieces, key=lambda p: p["stream_offset"]):
            if p["stream_offset"] != expected:
                raise ValueError("shared stream overlap or gap")
            expected += p["replicates"]
        seed = first["stream_seed"]
    else:
        if any(p["stream_seed"] != p["seed"] or p["stream_offset"]
               for p in pieces):
            raise ValueError("independent streams require their own seed and zero offset")
        seed = tuple(p["seed"] for p in pieces)
    seen = set()
    for p in pieces:
        for s in _chunk_stream(p["stream_seed"], p["stream_offset"],
                               p["replicates"]):
            if s in seen:
                raise ValueError("duplicate replicate seed")
            seen.add(s)
    n, k, m = first["n"], first["k"], first["draw_count"]
    counts, hist = first["counts"], first["overlap_counts"]
    pmf = overlap_pmf(n, k)
    groups = _overlap_groups(pmf, m-1)
    exceed = tuple(sum(p["exceedances"][i] for p in pieces) for i in range(2))
    p = tuple((e+1)/(replicates+1) for e in exceed)
    return {"evidence_type": EVIDENCE_TYPE, "formal_gate_advanced": False,
            "null": "IID_UNIFORM_UNORDERED_K_SUBSETS",
            "family": FAMILY, "alpha": 0.05, "replicates": replicates, "seed": seed,
            "marginal_frequency": _frequency_result(counts, m, n, k),
            "consecutive_overlap": _overlap_result(hist, pmf, groups, m, n, k),
            "exceedances": exceed, "p_values": p, **holm_bonferroni(p)}
