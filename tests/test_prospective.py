import copy
import math
import unittest

from ape.core import canonical_json, fingerprint
from ape.dashboard import summarize_receipts
from ape.mathematics import binary_brier, binary_log_loss, quantile_forecast_metrics, weighted_interval_score
from ape.prospective import (MAX_TARGETS, reconcile_manifest, seal_forecast_manifest,
                             verify_forecast_manifest)
from ape.research_memory import verify_exploratory_receipt


def payload(kind="binary"):
    shape = {"epsilon": 1e-6} if kind == "binary" else {"quantiles": [.1, .5, .9]}
    b, c = (.25, .75) if kind == "binary" else ([1., 2., 3.], [2., 3., 4.])
    return {**{k + "_sha256": c_ * 64 for k, c_ in zip(
        ("protocol", "model", "baseline", "code", "config", "source"), "abcdef")},
        "kind": kind, "cutoff": "2027-01-01T00:00:00Z", "issued_at": "2027-01-01T01:00:00Z",
        "formal_gate_advanced": False, **shape,
        "targets": [{"target_id": f"t{i}", "target_start": f"2027-01-{i+2:02d}T00:00:00Z",
                     "target_end": f"2027-01-{i+3:02d}T00:00:00Z",
                     "baseline": copy.deepcopy(b), "candidate": copy.deepcopy(c)}
                    for i in range(4)]}


def outcomes(labels):
    return {"reconciled_at": "2027-01-06T00:00:01Z", "source_sha256": "1" * 64,
            "targets": [{"target_id": f"t{i}", "label": v} for i, v in enumerate(labels)]}


class ProspectiveTests(unittest.TestCase):
    def test_binary_round_trip_exact_matched_scores(self):
        p = payload()
        before = canonical_json(p)
        m = seal_forecast_manifest(p)
        self.assertEqual(m, verify_forecast_manifest(m))
        self.assertEqual(before, canonical_json(p))
        p["targets"][0]["baseline"] = 0.
        self.assertEqual(m["targets"][0]["baseline"], .25)
        o = outcomes([1, 0, None, 1])
        r = reconcile_manifest(m, o)
        self.assertEqual(r["resolved_count"], 3)
        self.assertEqual(r["unknown_count"], 1)
        self.assertIsNone(r["outcomes"]["targets"][2]["label"])
        receipt = verify_exploratory_receipt(r["receipt"])
        self.assertEqual(receipt["paired_count"], 3)
        self.assertEqual(receipt["adverse_count"], 1)
        self.assertIsNone(receipt["paired_bootstrap_ci"])
        for arm, prob in (("baseline", .25), ("candidate", .75)):
            self.assertEqual(receipt["scores"][arm],
                             {"brier": binary_brier([prob]*3, [1,0,1]),
                              "log_loss": binary_log_loss([prob]*3, [1,0,1], epsilon=1e-6)})
        self.assertEqual(receipt["source_sha256"],
                         fingerprint({k:v for k,v in r.items() if k not in ("receipt","reconciliation_sha256")}))
        self.assertEqual(r["reconciliation_sha256"], fingerprint(
            {k:v for k,v in r.items() if k != "reconciliation_sha256"}))
        self.assertEqual(summarize_receipts([receipt])["paired_count"], 3)
        self.assertEqual(r, reconcile_manifest(m, dict(o, targets=list(reversed(o["targets"])))))
        o["targets"][0]["label"] = None
        self.assertEqual(r["outcomes"]["targets"][0]["label"], 1)

    def test_quantile_matched_full_grid_and_wis_subset(self):
        p = payload("quantile")
        p["quantiles"] = [.1, .2, .5, .9]
        for row in p["targets"]:
            row["baseline"] = [1., 1.5, 2., 3.]
            row["candidate"] = [2., 2.5, 3., 4.]
        m = seal_forecast_manifest(p)
        r = reconcile_manifest(m, outcomes([3., None, 2.5, 4.]))
        self.assertEqual(r["wis_quantiles"], [.1,.5,.9])
        y = [3.,2.5,4.]
        for arm in ("baseline", "candidate"):
            q = m["targets"][0][arm]
            full_metrics = quantile_forecast_metrics([q]*3, y, quantiles=p["quantiles"])
            for metric in ("mean_pinball","outer_interval_coverage","outer_interval_mean_width"):
                self.assertEqual(r["receipt"]["scores"][arm][metric], full_metrics[metric])
            self.assertEqual(r["receipt"]["scores"][arm]["wis"],
                             weighted_interval_score([[q[0],q[2],q[3]]]*3, y, quantiles=[.1,.5,.9]))
        self.assertEqual(summarize_receipts([r["receipt"]])["paired_count"], 3)

    def test_wis_complement_rounding_cannot_duplicate_levels(self):
        p = payload("quantile")
        p["quantiles"] = [.1, math.nextafter(.1, 1.), math.nextafter(.5, 0.), .5, .9]
        for row in p["targets"]:
            row["baseline"] = [1.,1.,2.,2.,3.]
            row["candidate"] = [2.,2.,3.,3.,4.]
        r = reconcile_manifest(seal_forecast_manifest(p), outcomes([3.,None,None,None]))
        self.assertEqual(r["wis_quantiles"], [.1,.5,.9])
        self.assertEqual(r["receipt"]["scores"]["baseline"]["wis"],
                         weighted_interval_score([[1.,2.,3.]], [3.], quantiles=[.1,.5,.9]))

    def test_asymmetric_grids_and_zero_resolved(self):
        p = payload("quantile")
        p["quantiles"] = [.1,.4,.9]
        m = seal_forecast_manifest(p)
        r = reconcile_manifest(m, outcomes([None]*4), block_length=1, seed=3)
        self.assertIsNone(r["receipt"]["scores"])
        self.assertEqual(r["wis_quantiles"], [])
        with self.assertRaisesRegex(ValueError, "symmetric central pair"):
            reconcile_manifest(m, outcomes([2.,None,None,None]))
        for kind in ("binary","quantile"):
            r = reconcile_manifest(seal_forecast_manifest(payload(kind)), outcomes([None]*4))
            self.assertEqual(r["unknown_count"], 4)
            self.assertEqual(r["resolved_count"], 0)
            receipt = verify_exploratory_receipt(r["receipt"])
            self.assertIsNone(receipt["scores"])
            self.assertIsNone(receipt["paired_bootstrap_ci"])
            self.assertEqual(receipt["disposition"], "PROSPECTIVE_PILOT_ACCUMULATING")
            self.assertEqual(summarize_receipts([receipt])["paired_count"], 0)

    def test_bootstrap_order_grouping_and_unknown(self):
        p = payload()
        p["targets"][1]["target_start"] = p["targets"][0]["target_start"]
        m = seal_forecast_manifest(p)
        o = outcomes([1,0,1,0])
        first = reconcile_manifest(m,o,block_length=1,seed=10,bootstrap_replicates=30)
        self.assertIsNotNone(first["receipt"]["paired_bootstrap_ci"])
        self.assertEqual(first["bootstrap"]["groups"],3)
        self.assertEqual(first, reconcile_manifest(m,o,block_length=1,seed=10,bootstrap_replicates=30))
        self.assertIsNone(reconcile_manifest(m,outcomes([1,0,None,0]),block_length=1,seed=10)["receipt"]["paired_bootstrap_ci"])
        self.assertIsNone(reconcile_manifest(m,o,block_length=2,seed=10)["receipt"]["paired_bootstrap_ci"])
        self.assertIsNone(reconcile_manifest(m,outcomes([None,0,1,None]))["receipt"]["paired_bootstrap_ci"])
        for kwargs in ({"block_length": True, "seed": 10}, {"block_length": 1}, {"seed": 1},
                       {"bootstrap_replicates": 0}, {"block_length":1,"seed":True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                reconcile_manifest(m,o,**kwargs)

    def test_zero_normalization_order_time_and_outcome_binding(self):
        p = payload("quantile")
        p["targets"][0]["baseline"][0] = -0.0
        p["cutoff"] = "2027-01-01T00:00:00+00:00"
        m = seal_forecast_manifest(p)
        self.assertNotIn("-0.0", canonical_json(m))
        p["targets"][0]["baseline"][0] = 0.0
        p["targets"].reverse()
        p["cutoff"] = "2027-01-01T00:00:00Z"
        self.assertEqual(m, seal_forecast_manifest(p))
        o = outcomes([-0.,None,None,None])
        r = reconcile_manifest(m,o)
        o["targets"][0]["label"] = 0.
        self.assertEqual(r, reconcile_manifest(m,o))
        o["source_sha256"] = "2"*64
        self.assertNotEqual(r["receipt"]["receipt_sha256"], reconcile_manifest(m,o)["receipt"]["receipt_sha256"])
        # Similar losses from distinct targets still have different provenance.
        o = outcomes([None,0.,None,None])
        self.assertNotEqual(r["receipt"]["receipt_sha256"], reconcile_manifest(m,o)["receipt"]["receipt_sha256"])

    def test_manifest_tampering_invalid_payload(self):
        m = seal_forecast_manifest(payload())
        cases = [dict(m, manifest_sha256="0"*64), dict(m, version="APE.ProspectiveManifest.v2"),
                 dict(m, formal_gate_advanced=True), dict(m, extra=10)]
        altered = copy.deepcopy(m)
        altered["targets"][0]["candidate"] = .1
        cases.append(altered)
        noncanonical = copy.deepcopy(m)
        noncanonical["cutoff"] = "2027-01-01T00:00:00+00:00"
        noncanonical["manifest_sha256"] = fingerprint({k:v for k,v in noncanonical.items() if k!="manifest_sha256"})
        cases.append(noncanonical)
        for bad in cases:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reconcile_manifest(bad, outcomes([None]*4))
        changes = ({"kind": []}, {"source_sha256":"A"*64}, {"code_sha256":"x"}, {"epsilon": True},
                   {"epsilon": 1e-300}, {"formal_gate_advanced":0},
                   {"cutoff": "2027-01-01T00:00:00-00:00"},
                   {"cutoff": "2027-01-01T00:00:00+01:00"},
                   {"cutoff": "2027-01-01T02:00:00Z"},
                   {"issued_at":"2027-01-02T00:00:00Z"}, {"targets":[]},
                   {"targets":[{}]*(MAX_TARGETS+1)})
        for change in changes:
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                seal_forecast_manifest(dict(payload(), **change))
        for change in ({"baseline":True},{"candidate":float("nan")},{"baseline":1.1},
                       {"target_id":"t1"},{"target_id":""},{"target_start":"2027-01-03T00:00:00Z"},
                       {"target_end":"2027-01-02T00:00:00Z"}):
            p = payload()
            p["targets"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                seal_forecast_manifest(p)
        for levels in ([.1,.9,.5],[.1,.5,.5],[0,.5,1],[.1,.5,float("inf")]):
            with self.subTest(levels=levels), self.assertRaises(ValueError):
                seal_forecast_manifest(dict(payload("quantile"),quantiles=levels))
        for vector in ([0.,2.,1.],[1.,True,2.],[1.,2.,float("inf")],[1.,2.],[1.,2.,2**54+1]):
            p = payload("quantile")
            p["targets"][0]["candidate"] = vector
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                seal_forecast_manifest(p)

    def test_outcomes_exact_alignment_and_time(self):
        m = seal_forecast_manifest(payload())
        for changes in ({"reconciled_at":"2027-01-06T00:00:00Z"},
                        {"reconciled_at":"2027-01-05T23:59:59Z"},
                        {"source_sha256":"x"*64}, {"extra":1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                reconcile_manifest(m, dict(outcomes([None]*4), **changes))
        for change in ({"target_id":"unknown"}, {"target_id":"t1"}, {"label":True},
                       {"label":.5},{"label":float("nan")},{"label":0.0}):
            o = outcomes([None]*4)
            o["targets"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                reconcile_manifest(m,o)
        o = outcomes([None]*4)
        o["targets"].pop()
        with self.assertRaisesRegex(ValueError, "explicit outcome row"):
            reconcile_manifest(m,o)
