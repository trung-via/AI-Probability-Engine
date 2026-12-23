"""F06 deterministic three-round synthetic check, not a scientific gate."""
import pathlib
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ape.core import canonical_json, fingerprint, parse_json
from ape.mathematics import binary_brier, binary_log_loss
from ape.research_memory import seal_exploratory_receipt, verify_exploratory_receipt
from ape.validation import Sample, chronological_split


def _blocks():
    # Freeze all three independent synthetic blocks before selecting hypotheses.
    held_patterns = ((0, 0, 1, 0), (0, 1, 0, 1), (1, 0, 1, 0))
    blocks = []
    for block, held in enumerate(held_patterns, 1):
        labels = (1, 1, 0, 1, 0, 1) + held
        origin = datetime(2020, block, 1, tzinfo=timezone.utc)
        rows = []
        for i, label in enumerate(labels):
            t = origin + timedelta(days=i)
            sample = Sample(f"block-{block}-{i}", "SYNTH", t.isoformat(),
                            (t + timedelta(hours=1)).isoformat(),
                            (t + timedelta(hours=2)).isoformat())
            rows.append((sample, label))
        blocks.append(tuple(rows))
    return tuple(blocks)


def _propose(prior):
    # This decision function receives only the previous immutable aggregate,
    # never either block's held labels, predictions, or sample-level feedback.
    if not prior:
        return {"name": "TRAIN_RATE", "weight": 1.0}
    receipt = verify_exploratory_receipt(parse_json(prior[-1]))
    scores = receipt["scores"]
    if (receipt["adverse_count"] and
            scores["candidate"]["brier"] > scores["baseline"]["brier"]):
        if len(prior) == 1:
            return {"name": "SHRINK_HALF", "weight": 0.5}
        return {"name": "RETAIN_CONSTANT", "weight": 0.0}
    return {"name": "TRAIN_RATE", "weight": 1.0}


def _run_blocks(blocks):
    """Private synthetic test seam; production fixture uses fixed blocks."""
    # The model function below receives only current train labels and a
    # hypothesis derived from prior validated aggregates.
    if len(blocks) != 3:
        raise ValueError("fixture requires three disjoint blocks")
    if (any(len(block) != 10 for block in blocks)
            or len({s.sample_id for block in blocks for s, _ in block}) != 30
            or any(max(s.label_available_at for s, _ in left) >= min(s.origin for s, _ in right)
                   for left, right in zip(blocks, blocks[1:]))):
        raise ValueError("fixture block overlap or shape mismatch")
    source_commitment = fingerprint([
        [(sample.sample_id, sample.origin, sample.label_end, sample.label_available_at, y)
         for sample, y in block] for block in blocks
    ])
    budget = 3
    protocol = {"trial_budget": budget, "source_sha256": source_commitment,
                "baseline_probability": 0.5, "epsilon": 1e-12,
                "split_widths": [4, 2, 4], "synthetic_only": True}
    protocol_commitment = fingerprint(protocol)
    receipts, evidence = [], []
    for index, rows in enumerate(blocks, 1):
        if len(receipts) >= budget:
            break
        proposal = _propose(tuple(receipts))
        samples = tuple(s for s, _ in rows)
        split = chronological_split(samples, calibration_start=samples[4].origin,
                                    test_start=samples[6].origin)
        # Only current train labels may enter model fitting.
        train_ids = {s.sample_id for s in split.train}
        train_labels = tuple(y for s, y in rows if s.sample_id in train_ids)
        rate = sum(train_labels) / len(train_labels)
        p = 0.5 + proposal["weight"] * (rate - 0.5)
        ids = [s.sample_id for s in split.test]
        predictions = [(sample_id, p) for sample_id in ids]
        prediction_digest = fingerprint(predictions)
        model_digest = fingerprint({"hypothesis": proposal, "train_ids": [s.sample_id for s in split.train],
                                    "rate": rate, "probability": p})
        prior_digest = (verify_exploratory_receipt(parse_json(receipts[-1]))["receipt_sha256"]
                        if receipts else None)
        round_protocol = {"protocol_sha256": protocol_commitment, "round": index,
                          "prior_receipt_sha256": prior_digest, "split_sha256": split.digest,
                          "model_sha256": model_digest, "prediction_sha256": prediction_digest,
                          "test_ids": ids}
        round_digest = fingerprint(round_protocol)

        # Only now reveal this block's synthetic test labels to the evaluator.
        outcomes = {s.sample_id: y for s, y in rows if s.sample_id in ids}
        ys = [outcomes[sample_id] for sample_id in ids]
        baseline = [0.5] * len(ys)
        candidate = [value for _, value in predictions]
        scores = {name: {"brier": binary_brier(pred, ys),
                         "log_loss": binary_log_loss(pred, ys, epsilon=protocol["epsilon"])}
                  for name, pred in (("baseline", baseline), ("candidate", candidate))}
        adverse = sum((value-y)**2 > (0.5-y)**2 for value, y in zip(candidate, ys))
        receipt = seal_exploratory_receipt({
            "kind": "binary", "protocol_sha256": round_digest,
            "source_sha256": fingerprint([(s.sample_id, s.origin, s.label_end, s.label_available_at, y)
                                          for s, y in rows]),
            "model_sha256": model_digest, "baseline_sha256": fingerprint({"probability": 0.5}),
            "scores": scores, "paired_bootstrap_ci": None,
            "paired_count": len(ys), "adverse_count": adverse, "trial_count": 1,
            "disposition": ("PROMISING_UNCERTAIN" if scores["candidate"]["brier"] < scores["baseline"]["brier"]
                            else "RETAIN_BASE_STOP"),
            "formal_gate_advanced": False,
        })
        # Only immutable serialized aggregate is retained for next proposal.
        receipts.append(canonical_json(receipt))
        evidence.append({"hypothesis": proposal, "round_protocol": round_protocol,
                         "train_ids": [s.sample_id for s in split.train],
                         "calibration_ids": [s.sample_id for s in split.calibration],
                         "test_ids": ids, "receipt_sha256": receipt["receipt_sha256"]})
    body = {"version": "APE.F06SyntheticLoop.v1", "synthetic_only": True,
            "formal_gate_advanced": False, "protocol": protocol,
            "protocol_sha256": protocol_commitment, "trials_used": len(receipts),
            "stop_reason": "TRIAL_BUDGET_EXHAUSTED" if len(receipts) == budget else "BLOCKS_EXHAUSTED",
            "rounds": evidence, "receipts": receipts}
    return {**body, "fixture_sha256": fingerprint(body)}


def run_fixture():
    """Use three distinct, pre-partitioned synthetic blocks, not hidden data."""
    return _run_blocks(_blocks())


if __name__ == "__main__":
    print(canonical_json(run_fixture()))
