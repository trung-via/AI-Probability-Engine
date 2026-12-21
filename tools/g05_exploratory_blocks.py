"""Exploratory whole-search controls on fixed, perfectly dependent blocks."""

from ape.core import canonical_json, fingerprint
from tools import g05_exploratory as iid

VERSION = "ape-g05-exploratory-blocks-v1"
SEED = 20261222
BLOCKS = 32
ROWS_PER_BLOCK = 4
CONDITIONS = (("clustered_null", .50, .50),
              ("persistent_strong", .80, .80),
              ("reversal", .80, .20))


def _evaluate_blocks(blocks, candidate):
    # Every member of each equal-sized block is identical by construction.
    # One representative gives identical Brier but only one Bernoulli vote.
    report = iid._evaluate(blocks, candidate)
    report["block_agreements"] = report.pop("evaluation_wins")
    report["block_null_p"] = report.pop("iid_null_p")
    return report


def _run(repetitions, seed):
    if type(repetitions) is not int or not 1 <= repetitions <= iid.REPETITIONS:
        raise ValueError("repetitions out of range")
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("seed out of range")
    config = {
        "version": VERSION, "seed": seed, "repetitions_per_condition": repetitions,
        "independent_blocks_per_partition": BLOCKS, "nominal_rows_per_block": ROWS_PER_BLOCK,
        "tail_unit": "INDEPENDENT_BLOCK", "alpha": iid.ALPHA,
        "relative_brier_mde": iid.RELATIVE_MDE,
        "candidates": [list(candidate) for candidate in iid.CANDIDATES],
        "conditions": [list(condition) for condition in CONDITIONS],
    }
    results = {}
    for name, research_agreement, evaluation_agreement in CONDITIONS:
        trials = []
        for iteration in range(repetitions):
            research = tuple(iid._rows(iid._stream(seed, VERSION + ":" + name, iteration, "research"),
                                       BLOCKS, research_agreement))
            selected, agreements = iid._research_search(research)
            evaluation = tuple(iid._rows(iid._stream(seed, VERSION + ":" + name, iteration, "evaluation"),
                                         BLOCKS, evaluation_agreement))
            trials.append({"iteration": iteration, "selected_index": selected,
                           "research_block_agreements": agreements,
                           **_evaluate_blocks(evaluation, iid.CANDIDATES[selected])})
        group = {"trials": trials,
                 "any_positive_discovery": iid._wilson(sum(t["discovery"] for t in trials), repetitions),
                 "brier_worse_than_baseline": iid._wilson(
                     sum(t["selected_brier"] > t["baseline_brier"] for t in trials), repetitions)}
        if name == "persistent_strong":
            group["correct_planted_detection"] = iid._wilson(
                sum(t["discovery"] and t["selected_index"] == 0 for t in trials), repetitions)
        results[name] = group
    return {"evidence_type": "PUBLIC_SYNTHETIC_EXPLORATORY_ONLY",
            "formal_acceptance_evaluated": False, "g05": "WAIT",
            "config": config, "config_digest": fingerprint(config), "results": results}


def main():
    print(canonical_json(_run(iid.REPETITIONS, SEED)))


if __name__ == "__main__":
    main()
