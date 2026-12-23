import copy
import unittest

from ape.core import canonical_json, fingerprint, parse_json
from ape.research_memory import seal_exploratory_receipt, verify_exploratory_receipt
from tools.f06_bounded_loop import _blocks, _propose, _run_blocks, run_fixture


def payload(kind="binary"):
    if kind == "binary":
        baseline = {"brier": .25, "log_loss": .693, "ece": .1}
        candidate = {"brier": .2, "log_loss": .65, "ece": -.0}
    else:
        baseline = {"mean_pinball": 1.1, "wis": 2.2,
                    "outer_interval_coverage": .7, "outer_interval_mean_width": 3.8}
        candidate = {"mean_pinball": 1., "wis": 2.,
                     "outer_interval_coverage": .8, "outer_interval_mean_width": 4.}
    return {"kind": kind, "protocol_sha256": "a"*64, "source_sha256": "b"*64,
            "model_sha256": "c"*64, "baseline_sha256": "d"*64,
            "scores": {"baseline": baseline, "candidate": candidate},
            "paired_bootstrap_ci": [-.1, -.0], "paired_count": 10,
            "adverse_count": 3, "trial_count": 1,
            "disposition": "PROMISING_UNCERTAIN", "formal_gate_advanced": False}


class ExploratoryReceiptTests(unittest.TestCase):
    def test_binary_and_quantile_canonical_receipts(self):
        for kind in ("binary", "quantile"):
            with self.subTest(kind=kind):
                data = payload(kind)
                before = canonical_json(data)
                receipt = seal_exploratory_receipt(data)
                self.assertEqual(before, canonical_json(data))
                self.assertNotIn("-0.0", canonical_json(receipt))
                self.assertEqual(receipt, verify_exploratory_receipt(receipt))
                body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
                self.assertEqual(receipt["receipt_sha256"], fingerprint(body))
                data["paired_bootstrap_ci"][0] = -.3
                self.assertEqual(receipt["paired_bootstrap_ci"], [-.1, 0.])
                positive_zero = payload(kind)
                positive_zero["paired_bootstrap_ci"][1] = 0.
                if kind == "binary":
                    positive_zero["scores"]["candidate"]["ece"] = 0.
                self.assertEqual(receipt, seal_exploratory_receipt(positive_zero))

    def test_optional_ece_and_null_interval(self):
        data = payload()
        for arm in data["scores"].values():
            del arm["ece"]
        data["paired_bootstrap_ci"] = None
        self.assertEqual(verify_exploratory_receipt(seal_exploratory_receipt(data))["scores"],
                         data["scores"])

    def test_empty_evidence_is_explicit(self):
        for disposition in ("INSUFFICIENT_DATA", "PROSPECTIVE_PILOT_ACCUMULATING"):
            data = payload()
            data.update(paired_count=0, adverse_count=0, trial_count=0, scores=None,
                        paired_bootstrap_ci=None, disposition=disposition)
            self.assertIsNone(verify_exploratory_receipt(seal_exploratory_receipt(data))["scores"])
            for change in ({"scores": payload()["scores"]},
                           {"paired_bootstrap_ci": [0., 0.]},
                           {"disposition": "PROMISING_EXPLORATORY"}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    seal_exploratory_receipt(dict(data, **change))

    def test_invalid_top_level_contract(self):
        for change in ({"kind": "other"}, {"kind": []}, {"disposition": "ADOPTED"},
                       {"disposition": []}, {"formal_gate_advanced": True},
                       {"formal_gate_advanced": 0}, {"model_sha256": "A"*64},
                       {"source_sha256": "x"*64}, {"protocol_sha256": "a"*63},
                       {"baseline_sha256": None}, {"trial_count": True},
                       {"trial_count": -1}, {"trial_count": 0},
                       {"paired_count": -1}, {"paired_count": 1.5},
                       {"adverse_count": 11}, {"adverse_count": False},
                       {"paired_bootstrap_ci": [.1, -.1]}, {"paired_bootstrap_ci": [0., float("nan")]},
                       {"paired_bootstrap_ci": [-2, 0]}, {"paired_bootstrap_ci": [True, 1]},
                       {"paired_bootstrap_ci": (-.1, .1)}, {"extra": 0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                seal_exploratory_receipt(dict(payload(), **change))
        for key in payload():
            broken = payload()
            del broken[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                seal_exploratory_receipt(broken)

    def test_invalid_metric_leaves_and_family(self):
        for kind, metric, value in (("binary", "brier", 1.001), ("binary", "ece", -0.1),
                                    ("binary", "log_loss", float("inf")),
                                    ("binary", "log_loss", True),
                                    ("quantile", "outer_interval_coverage", 1.01),
                                    ("quantile", "mean_pinball", -1),
                                    ("quantile", "wis", float("nan")),
                                    ("quantile", "outer_interval_mean_width", -1)):
            data = payload(kind)
            data["scores"]["candidate"][metric] = value
            with self.subTest(kind=kind, metric=metric), self.assertRaises(ValueError):
                seal_exploratory_receipt(data)
        data = payload()
        del data["scores"]["candidate"]["ece"]
        with self.assertRaises(ValueError):
            seal_exploratory_receipt(data)

    def test_receipt_tampering_is_rejected(self):
        receipt = seal_exploratory_receipt(payload())
        for key, value in (("trial_count", 2), ("receipt_sha256", "0"*64),
                           ("version", "APE.ExploratoryReceipt.v2"),
                           ("formal_gate_advanced", True), ("unknown", 5)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_exploratory_receipt(dict(receipt, **{key: value}))
        bad_zero = copy.deepcopy(receipt)
        bad_zero["paired_bootstrap_ci"][1] = -0.
        with self.assertRaises(ValueError):
            verify_exploratory_receipt(bad_zero)


class BoundedSyntheticLoopTests(unittest.TestCase):
    def test_three_round_reproducibility_and_budget(self):
        result = run_fixture()
        self.assertEqual(canonical_json(result), canonical_json(run_fixture()))
        self.assertEqual(result["protocol"]["trial_budget"], result["trials_used"])
        self.assertEqual(result["stop_reason"], "TRIAL_BUDGET_EXHAUSTED")
        self.assertEqual(len(result["receipts"]), 3)
        self.assertFalse(result["formal_gate_advanced"])
        self.assertTrue(result["synthetic_only"])
        self.assertEqual(result["fixture_sha256"],
                         fingerprint({k: v for k, v in result.items() if k != "fixture_sha256"}))
        names = [round_["hypothesis"]["name"] for round_ in result["rounds"]]
        self.assertEqual(names, ["TRAIN_RATE", "SHRINK_HALF", "RETAIN_CONSTANT"])
        all_ids = set()
        previous = None
        receipt_hashes = []
        for round_, text in zip(result["rounds"], result["receipts"]):
            receipt = verify_exploratory_receipt(parse_json(text))
            self.assertEqual(receipt["protocol_sha256"], fingerprint(round_["round_protocol"]))
            self.assertEqual(round_["round_protocol"]["prior_receipt_sha256"], previous)
            previous = receipt["receipt_sha256"]
            self.assertEqual(round_["receipt_sha256"], previous)
            receipt_hashes.append(previous)
            ids = round_["train_ids"] + round_["calibration_ids"] + round_["test_ids"]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertFalse(all_ids.intersection(ids))
            all_ids.update(ids)
            self.assertEqual(receipt["paired_count"], len(round_["test_ids"]))
            self.assertIsNone(receipt["paired_bootstrap_ci"])
            self.assertFalse(receipt["formal_gate_advanced"])
        self.assertEqual(len(set(receipt_hashes)), 3)
        self.assertEqual(len(all_ids), 30)
        first = parse_json(result["receipts"][0])
        self.assertGreater(first["scores"]["candidate"]["brier"], first["scores"]["baseline"]["brier"])
        self.assertGreater(first["adverse_count"], 0)
        # A different validated prior aggregate must select a different rule;
        # demonstrate that the fixture is actually evidence-driven.
        favorable = payload()
        favorable["scores"]["candidate"]["brier"] = .1
        text = canonical_json(seal_exploratory_receipt(favorable))
        self.assertEqual(_propose((text,))["name"], "TRAIN_RATE")
        self.assertNotEqual(_propose(tuple(result["receipts"][:1]))["name"], "TRAIN_RATE")

    def test_fresh_held_perturbation_does_not_change_own_frozen_prediction(self):
        original = run_fixture()
        blocks = _blocks()
        for changed in range(3):
            altered = list(blocks)
            altered[changed] = tuple((s, 1-y if i >= 6 else y)
                                     for i, (s, y) in enumerate(blocks[changed]))
            rerun = _run_blocks(tuple(altered))
            # Later hypotheses may legitimately adapt to previous aggregates;
            # never current or future held labels.
            for before, after in zip(original["rounds"][:changed+1], rerun["rounds"][:changed+1]):
                self.assertEqual(before["hypothesis"], after["hypothesis"])
                for key in ("model_sha256", "prediction_sha256", "split_sha256", "test_ids"):
                    self.assertEqual(before["round_protocol"][key], after["round_protocol"][key])
            self.assertNotEqual(original["protocol"]["source_sha256"], rerun["protocol"]["source_sha256"])

    def test_chronology_and_no_label_reuse(self):
        blocks = _blocks()
        self.assertTrue(all(blocks[i][-1][0].label_available_at < blocks[i+1][0][0].origin
                            for i in range(len(blocks)-1)))
        self.assertEqual(len({sample.sample_id for block in blocks for sample, _ in block}), 30)
        with self.assertRaises(ValueError):
            _run_blocks(blocks + blocks[:1])
        with self.assertRaises(ValueError):
            _run_blocks((blocks[0], blocks[0], blocks[2]))
