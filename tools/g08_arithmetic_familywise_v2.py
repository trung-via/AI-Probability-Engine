"""Opt-in G08 arithmetic controls with research-only block permutation.

This exploratory profile assumes exchangeable, equally sized label blocks
under the tested null; it does not guarantee calibration for arbitrary AR,
nonstationarity, or hidden outcomes. No gate or v1 behavior changes.
"""
import math
import random

from ape.core import fingerprint
from ape.mathematics import _integer, holm_bonferroni
from tools import g08_arithmetic_search as v1

VERSION = "ape-arithmetic-search-familywise-exploratory-v2"
BLOCK_LENGTH = 8
PERMUTATIONS = 399
MIN_BLOCKS = 6
FAMILY_SIZE = 9
ALPHA = .05
MIN_RESEARCH_R2 = .05
METRIC = "MSE_AFTER_COMMON_PARTITION_MAGNITUDE_SCALING"


def _catalog():
    # Keep v1 order except for y-x, an intercept/slope-equivalent copy of x-y.
    result = [basis for basis in v1._catalog()
              if basis != ["sub", ["var", "x1"], ["var", "x0"]]]
    if len(result) != FAMILY_SIZE:
        raise ValueError("unexpected v2 arithmetic catalog")
    return result


def _center(values):
    mean = math.fsum(values) / len(values)
    centered = tuple(v - mean for v in values)
    return mean, centered, math.fsum(v*v for v in centered)


def _block_products(xs, ys, blocks):
    width = BLOCK_LENGTH
    return tuple(tuple(math.fsum(xs[i*width+k] * ys[j*width+k] for k in range(width))
                       for j in range(blocks)) for i in range(blocks))


def _permute(tests, blocks, seed):
    """One paired block permutation schedule for every fit catalog slot."""
    observed = [abs(math.fsum(row[i] for i, row in enumerate(products)))
                for _, products, _ in tests]
    hits = [0] * len(tests)
    rng = random.Random(seed)
    indices = list(range(blocks))
    for _ in range(PERMUTATIONS) if tests else ():
        rng.shuffle(indices)
        for i, (_, products, _) in enumerate(tests):
            # Each norm is invariant to a full-block permutation, so compare
            # absolute products directly to avoid division-rounding ties.
            null = abs(math.fsum(row[j] for row, j in zip(products, indices)))
            hits[i] += null >= observed[i]
    for (trial, _, norm), stat, hit in zip(tests, observed, hits):
        trial["absolute_research_correlation"] = min(1., stat / norm)
        trial["permutation_exceedances"] = hit
        trial["research_p"] = (1 + hit) / (1 + PERMUTATIONS)


def _scale_mse(values, labels, scale):
    return v1._mse([v / scale for v in values], [y / scale for y in labels])


def _fit(research, blocks, seed):
    labels = [row[2] for row in research]
    scale_y = max(map(abs, labels)) or 1.
    mean_y, yc, vary = _center([y / scale_y for y in labels])
    baseline = ["const", math.fsum(labels) / len(labels)]
    base_values, base_id, base_nodes = v1._run_formula(baseline, research)
    base_loss = _scale_mse(base_values, labels, scale_y)
    baseline_trial = {"kind": "baseline", "status": "SCORED", "expression": baseline,
                      "candidate_sha256": base_id, "nodes": base_nodes, "research_mse": base_loss}
    family = []
    tests = []
    seen = {base_id}
    for i, basis in enumerate(_catalog()):
        trial = {"kind": "candidate", "catalog_index": i, "basis": basis,
                 "research_p": 1., "research_r2": None, "absolute_research_correlation": None,
                 "permutation_exceedances": None}
        family.append(trial)
        if not vary or not base_loss:
            trial.update(status="NOT_FIT", reason="NO_RESEARCH_VARIATION")
            continue
        try:
            raw, _, _ = v1._run_formula(basis, research)
        except ValueError:
            trial.update(status="REJECTED", reason="INVALID_BASIS_DOMAIN")
            continue
        scale_x = max(map(abs, raw)) or 1.
        mean_x, xc, varx = _center([z / scale_x for z in raw])
        if not varx:
            trial.update(status="REJECTED", reason="DEGENERATE_BASIS")
            continue
        slope = math.fsum(x * y for x, y in zip(xc, yc)) / varx
        intercept = mean_y - slope * mean_x
        # A division by scale fits within the existing inert evaluator even
        # when the equivalent physical reciprocal/slope is too large.
        expression = ["mul", ["const", scale_y], ["add", ["const", intercept],
                      ["mul", ["const", slope], ["div", basis, ["const", scale_x]]]]]
        try:
            prediction, key, nodes = v1._run_formula(expression, research)
        except (ValueError, OverflowError):
            trial.update(status="REJECTED", reason="INVALID_FITTED_DOMAIN")
            continue
        trial.update(expression=expression, candidate_sha256=key, nodes=nodes)
        if key in seen:
            trial.update(status="DUPLICATE", reason="EXACT_FORMULA_ID")
            continue
        seen.add(key)
        loss = _scale_mse(prediction, labels, scale_y)
        r2 = 1. - loss / base_loss
        score = loss / base_loss + v1.PENALTY * (nodes - base_nodes)
        if not math.isfinite(score):
            trial.update(status="REJECTED", reason="NONFINITE_RESEARCH_SCORE")
            continue
        trial.update(status="SCORED", research_mse=loss, research_r2=r2,
                     research_selection_score=score)
        # sqrt separately avoids multiplying small variances before scaling.
        tests.append((trial, _block_products(xc, yc, blocks), math.sqrt(varx) * math.sqrt(vary)))

    _permute(tests, blocks, seed)
    holm = holm_bonferroni([trial["research_p"] for trial in family], alpha=ALPHA)
    for trial, adjusted, rejected in zip(family, holm["adjusted_p_values"], holm["reject"]):
        trial.update(research_adjusted_p=adjusted, holm_rejected=rejected,
                     eligible=(rejected and trial["research_r2"] is not None
                               and trial["research_r2"] >= MIN_RESEARCH_R2))
    chosen = min((trial for trial in family if trial["eligible"]),
                 key=lambda t: (t["research_selection_score"], t["catalog_index"]), default=None)
    status = ("SELECTED_ON_RESEARCH" if chosen else "NO_RESEARCH_VARIATION"
              if not vary or not base_loss else "NO_RESEARCH_SELECTION")
    return baseline, chosen, [baseline_trial, *family], status, scale_y


def _held(baseline, chosen, rows):
    labels = [row[2] for row in rows]
    values, base_id, _ = v1._run_formula(baseline, rows)
    report = {"rows": len(rows), "baseline_sha256": base_id,
              "candidate_mse": None, "status": "NO_SELECTED_CANDIDATE"}
    prediction = []
    if chosen is not None:
        try:
            prediction, key, _ = v1._run_formula(chosen["expression"], rows)
        except ValueError:
            report["status"] = "SELECTED_EXPRESSION_INVALID_ON_HELD_ROWS"
        else:
            if key != chosen["candidate_sha256"]:
                raise ValueError("frozen formula ID mismatch")
    scale = max(map(abs, (*labels, *values, *prediction))) or 1.
    baseline_loss = _scale_mse(values, labels, scale)
    report.update(mse_scale=scale, baseline_mse=baseline_loss)
    if prediction:
        loss = _scale_mse(prediction, labels, scale)
        report.update(candidate_mse=loss, status="HELD_IMPROVEMENT" if loss < baseline_loss
                      else "NO_HELD_IMPROVEMENT")
    return report


def discover(research_rows, held_rows, *, seed):
    """Fit and select on ordered research blocks; score held only after freeze.

    Predeclare the seed and row order. Labels within a block stay together;
    the same full-block permutations are reused across the fixed family.
    Losses are squared after dividing predictions and labels by one shared
    positive scale within each partition. They are not raw physical MSE or
    directly comparable between partitions.
    """
    seed = _integer(seed, "permutation seed", 0, 2**64 - 1)
    research, held_input = v1._rows(research_rows), v1._rows(held_rows)
    blocks, remainder = divmod(len(research), BLOCK_LENGTH)
    if blocks < MIN_BLOCKS or remainder:
        raise ValueError("research needs at least six complete eight-row blocks")
    protocol = {"version": VERSION, "family_size": FAMILY_SIZE, "alpha": ALPHA,
                "block_length": BLOCK_LENGTH, "permutations": PERMUTATIONS, "seed": seed,
                "min_observed_research_r2": MIN_RESEARCH_R2, "complexity_penalty": v1.PENALTY,
                "metric": METRIC, "catalog_sha256": fingerprint(_catalog()),
                "p_model": "EXCHANGEABLE_EQUAL_LENGTH_LABEL_BLOCKS_EXPLORATORY"}
    baseline, chosen, attempts, status, scale = _fit(research, blocks, seed)
    frozen = {"profile": VERSION, "protocol_sha256": fingerprint(protocol),
              "research_sha256": fingerprint(research),
              "baseline": attempts[0]["candidate_sha256"],
              "selected": chosen["candidate_sha256"] if chosen else None}
    frozen_sha256 = fingerprint(frozen)
    held = _held(baseline, chosen, held_input)
    return {"evidence_type": "CALLER_SUPPLIED_PROVENANCE_UNVERIFIED_EXPLORATORY_ONLY",
            "g08": "WAIT", "scientific_acceptance_evaluated": False,
            "config": {**protocol, "actual_partition_rows": [len(research), held["rows"]]},
            "research_status": status, "research_mse_scale": scale, "attempts": attempts,
            "counts": {key.lower(): sum(t["status"] == key for t in attempts)
                       for key in ("SCORED", "REJECTED", "DUPLICATE", "NOT_FIT")},
            "frozen_candidate": frozen, "frozen_sha256": frozen_sha256, "held": held}
