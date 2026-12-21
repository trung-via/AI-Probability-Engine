"""Public synthetic controls for a fixed nonlinear and periodic rule search."""
from itertools import combinations

from ape.core import canonical_json, fingerprint
from tools import g05_exploratory as iid

VERSION = "ape-g05-exploratory-formula-v1"
SEED = 20261223
RULES = (
    tuple(("xor", i, j, sense) for i, j in combinations(range(4), 2) for sense in (1, -1))
    + tuple(("wave", period, shift, sense)
            for period in (4, 8, 16) for shift in (0, 1) for sense in (1, -1))
)
CONDITIONS = (("null", None, .5),
              ("planted_xor", ("xor", 0, 1, 1), .8),
              ("planted_wave", ("wave", 8, 1, 1), .8))


def _vote(rule, features, index):
    kind, a, b, sense = rule
    bit = features[a] ^ features[b] if kind == "xor" else int((index + b) % a < a // 2)
    return bit if sense == 1 else 1 - bit


def _rows(rng, start, count, planted, agreement):
    for index in range(start, start + count):
        features = tuple(int(rng.random() < .5) for _ in range(4))
        votes = tuple(_vote(rule, features, index) for rule in RULES)
        goal = 0 if planted is None else votes[planted]
        label = goal if rng.random() < agreement else 1 - goal
        yield votes, label


def _search(rows):
    counts = [sum(votes[i] == label for votes, label in rows) for i in range(len(RULES))]
    return max(range(len(counts)), key=counts.__getitem__), counts


def _run(repetitions, seed):
    if type(repetitions) is not int or not 1 <= repetitions <= iid.REPETITIONS:
        raise ValueError("repetitions out of range")
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("seed out of range")
    config = {
        "version": VERSION, "seed": seed, "repetitions_per_condition": repetitions,
        "research_indices": [0, iid.RESEARCH_ROWS],
        "evaluation_indices": [iid.RESEARCH_ROWS, iid.RESEARCH_ROWS + iid.EVALUATION_ROWS],
        "rules": [list(rule) for rule in RULES], "alpha": iid.ALPHA,
        "relative_brier_mde": iid.RELATIVE_MDE,
        "conditions": [[name, None if rule is None else list(rule), agreement]
                       for name, rule, agreement in CONDITIONS],
    }
    results = {}
    for condition, rule, agreement in CONDITIONS:
        planted = None if rule is None else RULES.index(rule)
        trials = []
        for i in range(repetitions):
            tag = VERSION + ":" + condition
            research = tuple(_rows(iid._stream(seed, tag, i, "research"), 0,
                                   iid.RESEARCH_ROWS, planted, agreement))
            selected, counts = _search(research)
            evaluation = tuple(_rows(iid._stream(seed, tag, i, "evaluation"), iid.RESEARCH_ROWS,
                                     iid.EVALUATION_ROWS, planted, agreement))
            trials.append({"iteration": i, "selected_index": selected,
                           "research_agreements": counts, **iid._evaluate(evaluation, (selected, 1))})
        group = {"trials": trials,
                 "any_discovery": iid._wilson(sum(t["discovery"] for t in trials), repetitions)}
        if planted is not None:
            group["correct_rule_detection"] = iid._wilson(
                sum(t["discovery"] and t["selected_index"] == planted for t in trials), repetitions)
            group["non_target_discovery"] = iid._wilson(
                sum(t["discovery"] and t["selected_index"] != planted for t in trials), repetitions)
        results[condition] = group
    return {"evidence_type": "PUBLIC_SYNTHETIC_EXPLORATORY_ONLY",
            "formal_acceptance_evaluated": False, "g05": "WAIT",
            "config": config, "config_digest": fingerprint(config), "results": results}


def main():
    print(canonical_json(_run(iid.REPETITIONS, SEED)))


if __name__ == "__main__":
    main()
