"""Public IID whole-search control harness; never a scientific gate decision."""

import hashlib
import math
import random

from ape.core import canonical_json, fingerprint
from ape.mathematics import binary_brier

VERSION = "ape-g05-exploratory-iid-v1"
REPETITIONS = 200
SEED = 20261221
RESEARCH_ROWS = 128
EVALUATION_ROWS = 128
FEATURES = 4
ALPHA = 0.05
RELATIVE_MDE = 0.01
CONDITIONS = (("null", 0.50), ("weak", 0.55), ("strong", 0.75))
CANDIDATES = tuple((i, direction) for i in range(FEATURES) for direction in (1, -1))


def _stream(seed, condition, iteration, partition):
    key = f"{VERSION}:{seed}:{condition}:{iteration}:{partition}".encode("ascii")
    return random.Random(int.from_bytes(hashlib.sha256(key).digest(), "big"))


def _rows(rng, count, agreement):
    for _ in range(count):
        features = tuple(int(rng.random() < .5) for _ in range(FEATURES))
        label = features[0] if rng.random() < agreement else 1 - features[0]
        yield features, label


def _prediction(features, candidate):
    index, direction = candidate
    return features[index] if direction == 1 else 1 - features[index]


def _research_search(rows):
    # Identical fixed-amplitude scores are ordered by agreements (Brier).
    counts = [sum(_prediction(x, candidate) == y for x, y in rows)
              for candidate in CANDIDATES]
    selected = max(range(len(counts)), key=counts.__getitem__)
    return selected, counts


def _null_tail(wins, n):
    # Conditional on a fixed evaluation prediction sequence under IID fair labels.
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / (1 << n)


def _evaluate(rows, candidate):
    labels = [y for _, y in rows]
    direction = [_prediction(x, candidate) for x, _ in rows]
    n = len(labels)
    wins = sum(d == y for d, y in zip(direction, labels))
    baseline = binary_brier([.5] * n, labels)
    challenger = binary_brier([.6 if d else .4 for d in direction], labels)
    skill = 1 - challenger / baseline
    p_value = _null_tail(wins, n)
    return {"evaluation_wins": wins, "baseline_brier": baseline,
            "selected_brier": challenger, "relative_brier_gain": skill,
            "iid_null_p": p_value,
            "discovery": p_value <= ALPHA and skill >= RELATIVE_MDE}


def _wilson(successes, n):
    z = 1.959963984540054
    p = successes / n
    denominator = 1 + z*z/n
    center = (p + z*z/(2*n)) / denominator
    half_width = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / denominator
    return {"count": successes, "runs": n, "rate": p,
            "wilson_95": [0.0 if successes == 0 else center-half_width,
                          1.0 if successes == n else center+half_width]}


def _run(repetitions, seed):
    if type(repetitions) is not int or not 1 <= repetitions <= REPETITIONS:
        raise ValueError("repetitions out of range")
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("seed out of range")
    config = {"version": VERSION, "seed": seed, "repetitions_per_condition": repetitions,
              "research_rows": RESEARCH_ROWS, "evaluation_rows": EVALUATION_ROWS,
              "candidates": [list(item) for item in CANDIDATES], "alpha": ALPHA,
              "relative_brier_mde": RELATIVE_MDE,
              "conditions": [[name, p] for name, p in CONDITIONS]}
    results = {}
    for condition, probability in CONDITIONS:
        trials = []
        for i in range(repetitions):
            research = tuple(_rows(_stream(seed, condition, i, "research"),
                                   RESEARCH_ROWS, probability))
            selected, scores = _research_search(research)
            evaluation = tuple(_rows(_stream(seed, condition, i, "evaluation"),
                                     EVALUATION_ROWS, probability))
            trials.append({"iteration": i, "selected_index": selected,
                           "research_agreements": scores,
                           **_evaluate(evaluation, CANDIDATES[selected])})
        report = {"trials": trials,
                  "any_discovery": _wilson(sum(t["discovery"] for t in trials), repetitions)}
        if condition != "null":
            report["planted_detection"] = _wilson(
                sum(t["discovery"] and t["selected_index"] == 0 for t in trials), repetitions)
            report["wrong_candidate_discovery"] = _wilson(
                sum(t["discovery"] and t["selected_index"] != 0 for t in trials), repetitions)
        results[condition] = report
    return {"evidence_type": "PUBLIC_SYNTHETIC_EXPLORATORY_ONLY",
            "formal_acceptance_evaluated": False, "g05": "WAIT",
            "config": config, "config_digest": fingerprint(config), "results": results}


def main():
    print(canonical_json(_run(REPETITIONS, SEED)))


if __name__ == "__main__":
    main()
