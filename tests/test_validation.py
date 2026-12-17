import dataclasses
import unittest

from ape.validation import (Sample, Split, chronological_split,
                            FeatureRevision, audit_features,
                            SyntheticHoldoutCustodian)

def day(n):
    return f"2025-01-{n:02d}T00:00:00Z"

def sample(i, origin, end, available=None, entity="A"):
    return Sample(i, entity, day(origin), day(end), day(available or end))

def fixture():
    return [sample("tr1", 1, 2), sample("tr2", 3, 4, 5),
            sample("tr3", 3, 4, entity="B"),
            sample("ca1", 5, 6), sample("ca2", 5, 6, entity="B"),
            sample("ca3", 7, 8, 9), sample("te1", 9, 10),
            sample("te2", 9, 10, entity="B")]

def split_fixture():
    return chronological_split(fixture(), calibration_start=day(5), test_start=day(9))

class ValidationTests(unittest.TestCase):
    def test_global_chronology_purge_ties_and_exact_equality(self):
        result = split_fixture()
        self.assertEqual([s.sample_id for s in result.train], ["tr1", "tr3"])
        self.assertEqual([s.sample_id for s in result.calibration], ["ca1", "ca2"])
        self.assertEqual([s.sample_id for s in result.test], ["te1", "te2"])
        self.assertEqual([s.sample_id for s in result.purged], ["tr2", "ca3"])
        self.assertEqual(result.digest, chronological_split(
            reversed(fixture()), calibration_start=day(5), test_start=day(9)).digest)

    def test_next_raw_origin_even_if_purged(self):
        rows = [sample("t1", 1, 2), sample("t2", 3, 6),
                sample("c1", 5, 9), sample("c2", 7, 8),
                sample("h1", 9, 10)]
        s = chronological_split(rows, calibration_start=day(5), test_start=day(9))
        self.assertEqual([x.sample_id for x in s.purged], ["t2", "c1"])

    def test_same_origin_timezone_normalization(self):
        a = Sample("a", "A", "2025-01-05T07:00:00+07:00", day(6), day(6))
        s = chronological_split(fixture() + [a], calibration_start=day(5), test_start=day(9))
        self.assertEqual([x.sample_id for x in s.calibration], ["a", "ca1", "ca2"])
        with self.assertRaises(dataclasses.FrozenInstanceError):
            a.entity = "other"

    def test_duplicate_and_empty_and_inverted(self):
        for rows, cal, test in [(fixture()+[fixture()[0]], 5, 9),
                                (fixture(), 1, 9), (fixture(), 9, 5),
                                ([sample("t", 1, 5), sample("c", 5, 6),
                                  sample("h", 9, 10)], 5, 9)]:
            with self.subTest(rows=rows, cal=cal):
                with self.assertRaises(ValueError):
                    chronological_split(rows, calibration_start=day(cal), test_start=day(test))

    def test_invalid_metadata_and_manual_split(self):
        for args in [("a", "A", "2025-01-01T00:00:00", day(2), day(2)),
                     ("a", "A", day(2), day(1), day(2)),
                     ("a", "A", day(1), day(3), day(2)),
                     ("", "A", day(1), day(2), day(2)),
                     ("a", "A", "2025-01-01T00:00:00.0000001Z", day(2), day(2))]:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    Sample(*args)
        with self.assertRaises(ValueError):
            Split((sample("a",1,5),), (sample("b",5,6),),
                  (sample("c",9,10),), (), day(5), day(9))

    def test_future_revision_rejection_and_asof_success(self):
        s = sample("x", 5, 6)
        old = FeatureRevision("A", "x", day(1), day(2), "v1")
        current = FeatureRevision("A", "x", day(1), day(5), "v2")
        future = FeatureRevision("A", "x", day(1), day(6), "v3")
        catalog = [old, current, future]
        self.assertEqual(audit_features(s, [current], catalog),
                         audit_features(s, [current], reversed(catalog)))
        for selected in ([old], [future], [current,current], [FeatureRevision(
                "A","x",day(1),day(5),"missing")]):
            with self.assertRaises(ValueError):
                audit_features(s, selected, catalog)

    def test_ambiguous_revision_and_wrong_entity(self):
        s = sample("x", 5, 6)
        a = FeatureRevision("A", "x", day(1), day(2), "v1")
        b = FeatureRevision("A", "x", day(1), day(2), "v2")
        c = FeatureRevision("B", "x", day(1), day(2), "v1")
        for selected, catalog in [([a],[a,b]), ([a],[a,a]), ([c],[c])]:
            with self.assertRaises(ValueError):
                audit_features(s, selected, catalog)
        with self.assertRaises(ValueError):
            FeatureRevision("A","x",day(3),day(2),"v1")

    def test_freeze_and_single_release(self):
        s = split_fixture()
        custodian = SyntheticHoldoutCustodian(s, "demo", [("te2",1),("te1",0)])
        view = custodian.research_view()
        self.assertEqual(view.test_ids, ("te1","te2"))
        self.assertEqual(set(dataclasses.asdict(view)), {"protocol_id","split_digest","test_ids","sealed_commitment"})
        with self.assertRaises(ValueError):
            custodian.release(None)
        receipt = custodian.freeze("a"*64, [("te2",.9),("te1",.1)], epsilon=1e-6)
        with self.assertRaises(ValueError):
            custodian.release(dataclasses.replace(receipt, candidate_digest="b"*64))
        with self.assertRaises(ValueError):
            custodian.freeze("a"*64, [("te2",.9),("te1",.1)],epsilon=1e-6)
        report = custodian.release(receipt)
        self.assertAlmostEqual(report["brier"], .01)
        self.assertTrue(report["synthetic_only"])
        self.assertNotIn("outcomes", report)
        with self.assertRaises(ValueError):
            custodian.release(receipt)

    def test_receipt_is_bound_to_one_sealed_instance(self):
        s = split_fixture()
        a = SyntheticHoldoutCustodian(s, "demo", [("te1",0),("te2",1)])
        b = SyntheticHoldoutCustodian(s, "demo", [("te1",1),("te2",0)])
        p = [("te1",.1),("te2",.9)]
        ra = a.freeze("a"*64,p,epsilon=1e-6)
        rb = b.freeze("a"*64,p,epsilon=1e-6)
        self.assertNotEqual(ra.view.sealed_commitment, rb.view.sealed_commitment)
        with self.assertRaises(ValueError):
            b.release(ra)
        self.assertAlmostEqual(b.release(rb)["brier"],.81)

    def test_bad_holdout_ids_and_freeze_inputs(self):
        s = split_fixture()
        with self.assertRaises(ValueError):
            SyntheticHoldoutCustodian(s, "demo", [("ca1",0),("te1",1)])
        c = SyntheticHoldoutCustodian(s, "demo", [("te1",0),("te2",1)])
        for digest, p, eps in [("bad",[("te1",.1),("te2",.9)],1e-6),
                               ("a"*64,[("ca1",.1),("te2",.9)],1e-6),
                               ("a"*64,[("te1",.1),("te1",.9)],1e-6),
                               ("a"*64,[("te1",float("nan")),("te2",.9)],1e-6),
                               ("a"*64,[("te1",.1),("te2",.9)],0)]:
            with self.assertRaises(ValueError):
                c.freeze(digest,p,epsilon=eps)
        self.assertTrue(c.release(c.freeze("a"*64,[("te1",0),("te2",1)],epsilon=1e-6))["synthetic_only"])

if __name__ == "__main__":
    unittest.main()
