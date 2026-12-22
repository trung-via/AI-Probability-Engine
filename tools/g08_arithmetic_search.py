"""Deterministic finite arithmetic search for public numeric engineering controls."""

import math
import random

from ape.bounded_formula import evaluate_expression
from ape.core import canonical_json, fingerprint

VERSION = "ape-arithmetic-search-exploratory-v1"
MAX_TRIALS = 30
MAX_ROWS = 256
ROW_MAGNITUDE = 1000
PENALTY = .01
MIN_RESEARCH_GAIN = .10
PUBLIC_ROWS = (64, 32)
PUBLIC_SEEDS = (20261224, 20261225)
CONFIG = {"version": VERSION,
          "trial_budget": MAX_TRIALS, "complexity_penalty": PENALTY,
          "min_penalized_research_gain": MIN_RESEARCH_GAIN,
          "metric": "MEAN_SQUARED_NUMERIC_ERROR"}


def _catalog():
    x, y = ["var", "x0"], ["var", "x1"]
    return [x, y, ["mul", x, x], ["mul", x, y], ["mul", y, y], ["add", x, y],
            ["sub", x, y], ["sub", y, x], ["div", x, y], ["div", y, x]]


def _rows(rows):
    if type(rows) not in (list, tuple) or not 2 <= len(rows) <= MAX_ROWS:
        raise ValueError("bounded numeric rows required")
    for row in rows:
        if (type(row) not in (list, tuple) or len(row) != 3
                or any(type(v) not in (int, float) or not -ROW_MAGNITUDE <= v <= ROW_MAGNITUDE for v in row)):
            raise ValueError("invalid numeric control row")
    return tuple(tuple(float(v) for v in row) for row in rows)


def _used(expr):
    if expr[0] == "var":
        return {expr[1]}
    if expr[0] == "const":
        return set()
    return set().union(*(_used(child) for child in expr[1:]))


def _run_formula(expr, rows):
    used = _used(expr)  # Only fully internal, fixed-catalog ASTs passed here.
    first = None
    values = []
    for x, y, _ in rows:
        result = evaluate_expression(expr, {k: (x if k == "x0" else y) for k in used})
        if first is None:
            first = result
        values.append(result["value"])
    return values, first["expression_sha256"], first["complexity"]["nodes"]


def _mse(predictions, labels):
    return math.fsum((p - y) ** 2 for p, y in zip(predictions, labels)) / len(labels)


def _fit_search(research):
    labels = [row[2] for row in research]
    n = len(research)
    mean_y = math.fsum(labels) / n
    baseline = ["const", mean_y]
    values, baseline_id, baseline_nodes = _run_formula(baseline, research)
    base_mse = _mse(values, labels)
    attempts = [{"kind": "baseline", "status": "SCORED", "candidate_sha256": baseline_id,
                 "expression": baseline, "research_mse": base_mse, "nodes": baseline_nodes}]
    catalog = _catalog()
    if len(catalog) + 1 > MAX_TRIALS:
        raise ValueError("candidate budget exceeded")
    best = None
    seen = {baseline_id}
    if base_mse == 0:
        return baseline, None, attempts, "NO_RESEARCH_VARIATION"
    for index, basis in enumerate(catalog):
        trial = {"kind": "candidate", "catalog_index": index, "basis": basis}
        attempts.append(trial)
        try:
            z, _, _ = _run_formula(basis, research)
        except ValueError:
            trial.update(status="REJECTED", reason="INVALID_BASIS_DOMAIN")
            continue
        mean_z = math.fsum(z) / n
        variance = math.fsum((v - mean_z) ** 2 for v in z)
        if variance == 0:
            trial.update(status="REJECTED", reason="DEGENERATE_BASIS")
            continue
        try:
            slope = math.fsum((v - mean_z) * (y - mean_y) for v, y in zip(z, labels)) / variance
            intercept = mean_y - slope * mean_z
            expression = ["add", ["const", intercept], ["mul", ["const", slope], basis]]
            values, candidate_id, nodes = _run_formula(expression, research)
        except (ValueError, OverflowError):
            trial.update(status="REJECTED", reason="INVALID_FITTED_DOMAIN")
            continue
        trial.update(candidate_sha256=candidate_id, expression=expression, nodes=nodes)
        if candidate_id in seen:
            trial.update(status="DUPLICATE", reason="EXACT_FORMULA_ID")
            continue
        seen.add(candidate_id)
        loss = _mse(values, labels)
        score = loss / base_mse + PENALTY * (nodes - baseline_nodes)
        # Overflow in relative scoring must not cause an invalid JSON report.
        if not math.isfinite(score):
            trial.update(status="REJECTED", reason="NONFINITE_RESEARCH_SCORE")
            continue
        trial.update(status="SCORED", research_mse=loss, research_selection_score=score)
        if best is None or score < best["research_selection_score"]:
            best = trial
    chosen = best if best is not None and best["research_selection_score"] <= 1 - MIN_RESEARCH_GAIN else None
    return baseline, chosen, attempts, "SELECTED_ON_RESEARCH" if chosen else "NO_RESEARCH_SELECTION"


def _evaluate_held(baseline, chosen, rows):
    labels = [row[2] for row in rows]
    values, base_id, _ = _run_formula(baseline, rows)
    base_loss = _mse(values, labels)
    report = {"rows": len(rows), "baseline_sha256": base_id, "baseline_mse": base_loss,
              "candidate_mse": None, "status": "NO_SELECTED_CANDIDATE"}
    if chosen is not None:
        try:
            values, actual_id, _ = _run_formula(chosen["expression"], rows)
        except ValueError:
            return {**report, "status": "SELECTED_EXPRESSION_INVALID_ON_HELD_ROWS"}
        if actual_id != chosen["candidate_sha256"]:
            raise ValueError("frozen formula ID mismatch")
        loss = _mse(values, labels)
        report.update(candidate_mse=loss, status="HELD_IMPROVEMENT" if loss < base_loss
                      else "NO_HELD_IMPROVEMENT")
    return report


def discover(research_rows, held_rows):
    """Validate both public caller partitions before fitting; score the frozen candidate once."""
    research = _rows(research_rows)
    held_input = _rows(held_rows)
    baseline, chosen, attempts, status = _fit_search(research)
    frozen = {"profile": VERSION, "baseline": attempts[0]["candidate_sha256"],
              "selected": chosen["candidate_sha256"] if chosen else None}
    held = _evaluate_held(baseline, chosen, held_input)
    counts = {kind.lower(): sum(a["status"] == kind for a in attempts)
              for kind in ("SCORED", "REJECTED", "DUPLICATE")}
    return {"evidence_type": "CALLER_SUPPLIED_PROVENANCE_UNVERIFIED_EXPLORATORY_ONLY", "g08": "WAIT",
            "scientific_acceptance_evaluated": False,
            "config": {**CONFIG, "actual_partition_rows": [len(research), held["rows"]]},
            "research_status": status, "attempts": attempts, "counts": counts,
            "frozen_candidate": frozen, "frozen_sha256": fingerprint(frozen), "held": held}


def _control_rows(case, seed, count):
    generator = random.Random(seed)
    rows = []
    for _ in range(count):
        x, y = generator.uniform(-2, 2), generator.uniform(-2, 2)
        label = 1 + 1.75 * x * y if case == "planted" else generator.uniform(-2, 2)
        rows.append((x, y, label))
    return rows


def main():
    reports = {}
    for case in ("planted", "null"):
        research = _control_rows(case, PUBLIC_SEEDS[0], PUBLIC_ROWS[0])
        held = _control_rows(case, PUBLIC_SEEDS[1], PUBLIC_ROWS[1])
        report = discover(research, held)
        report["evidence_type"] = "PUBLIC_SYNTHETIC_EXPLORATORY_ONLY"
        report["public_generator"] = {"case": case, "seeds": list(PUBLIC_SEEDS),
                                      "nominal_partition_rows": list(PUBLIC_ROWS)}
        reports[case] = report
    print(canonical_json(reports))


if __name__ == "__main__":
    main()
