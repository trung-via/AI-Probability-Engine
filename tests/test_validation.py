import dataclasses
from datetime import timedelta
import unittest
from unittest.mock import patch

from ape.validation import (Sample, Split, chronological_split, rolling_origin_splits,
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



class Audit04Tests(unittest.TestCase):
    def test_opt_in_shared_entity_is_exact_and_still_as_of(self):
        observed = sample("s", 8, 9, entity="STOCK")
        old = FeatureRevision("INDEX", "close", day(6), day(6), "old")
        current = FeatureRevision("INDEX", "close", day(6), day(7), "new")
        future = FeatureRevision("INDEX", "close", day(6), day(9), "future")
        same_time = FeatureRevision("INDEX", "close", day(6), day(7), "tie")
        catalog = (old, current, future)
        with self.assertRaisesRegex(ValueError, "future or wrong-entity"):
            audit_features(observed, [current], catalog)
        fingerprint = audit_features(observed, [current], catalog, shared_entities=("INDEX",))
        self.assertEqual(fingerprint, audit_features(observed, [current], reversed(catalog), shared_entities=("INDEX",)))
        for selected, revisions, cause in ((future, catalog, "future or wrong-entity"),
                                            (current, (*catalog, same_time), "stale or ambiguous"),
                                            (old, catalog, "stale or ambiguous"),
                                            (current, [old, future], "absent")):
            with self.subTest(cause=cause), self.assertRaisesRegex(ValueError, cause):
                audit_features(observed, [selected], revisions, shared_entities=("INDEX",))
        for shared in (["INDEX"], ("*",), ("IN*",), ("INDEX", "INDEX"), ("",), (True,),
                       tuple(str(i) for i in range(65))):
            with self.subTest(shared=shared), self.assertRaisesRegex(ValueError, "shared_entities"):
                audit_features(observed, [current], catalog, shared_entities=shared)
        with self.assertRaisesRegex(ValueError, "wrong-entity"):
            audit_features(observed, [current], catalog, shared_entities=("INDEX2",))

    def test_audit_50_by_10000_key_visits_bound(self):
        observed = sample("s", 8, 9)
        catalog = [FeatureRevision("A", f"f{i}", day(6), day(7), "new") for i in range(10_000)]
        selected = catalog[::200]
        key = FeatureRevision.key.fget
        visited = 0

        def count(revision):
            nonlocal visited
            visited += 1
            return key(revision)

        with patch.object(FeatureRevision, "key", property(count)):
            result = audit_features(observed, selected, catalog)
        self.assertEqual(visited, len(catalog) + len(selected))
        self.assertEqual(result, audit_features(observed, reversed(selected), reversed(catalog)))

    @staticmethod
    def rows():
        # Labels are complete before the next UTC origin unless a test changes them.
        return tuple(Sample(str(i), "A", day(i), f"2025-01-{i:02d}T12:00:00Z",
                            f"2025-01-{i:02d}T12:00:00Z") for i in range(1, 15))

    def test_rolling_expanding_sliding_zero_embargo_exact_split(self):
        rows = self.rows()
        tied = Sample("tie5", "B", "2025-01-05T07:00:00+07:00",
                      "2025-01-05T12:00:00Z", "2025-01-05T12:00:00Z")
        rows = rows + (tied,)
        params = dict(train_origins=4, calibration_origins=2, test_origins=2)
        expanding = tuple(rolling_origin_splits(reversed(rows), **params))
        sliding = tuple(rolling_origin_splits(rows, expanding=False, **params))
        self.assertEqual(len(expanding), 4)
        self.assertEqual(expanding[0], sliding[0])
        for k, (e, s) in enumerate(zip(expanding, sliding)):
            offset = 2 * k
            end = day(9 + offset)
            for fold, start in ((e, day(1)), (s, day(1 + offset))):
                expected = chronological_split([r for r in rows
                                                 if start[:10] <= r.origin[:10] < end[:10]],
                                               calibration_start=day(5 + offset), test_start=day(7 + offset))
                self.assertEqual(fold.split, expected)
                self.assertEqual(fold.embargoed, ())
            self.assertEqual(e.split.test, s.split.test)
        ids = [r.sample_id for f in expanding for r in f.split.test]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([r.sample_id for r in expanding[0].split.calibration], ["5", "tie5", "6"])
        stepped = tuple(rolling_origin_splits(rows, step_origins=3, **params))
        self.assertEqual([[r.sample_id for r in f.split.test] for f in stepped],
                         [["7", "8"], ["10", "11"], ["13", "14"]])

    def test_count_and_duration_embargo_are_earliest_label_cutoffs(self):
        rows = list(self.rows())
        # Available exactly at the count cutoff, with origins before the gap.
        rows[1] = dataclasses.replace(rows[1], label_available_at=day(5))
        rows[6] = dataclasses.replace(rows[6], label_available_at=day(9))
        rows.append(Sample("tie5", "B", day(5), day(6), day(6)))
        params = dict(train_origins=5, calibration_origins=4, test_origins=2)
        raw = next(rolling_origin_splits(rows, **params))
        self.assertEqual([s.sample_id for s in raw.split.purged], ["tie5"])
        self.assertEqual(raw.embargoed, ())
        count = next(rolling_origin_splits(rows, embargo_origins=1, **params))
        self.assertEqual([s.sample_id for s in count.embargoed], ["2", "5", "tie5", "7", "9"])
        self.assertEqual([s.sample_id for s in count.split.train], ["1", "3", "4"])
        self.assertEqual([s.sample_id for s in count.split.calibration], ["6", "8"])
        duration = next(rolling_origin_splits(rows, embargo_duration=timedelta(hours=36), **params))
        self.assertEqual([s.sample_id for s in duration.embargoed], ["2", "4", "5", "tie5", "7", "8", "9"])
        combined = next(rolling_origin_splits(rows, embargo_origins=1,
                                              embargo_duration=timedelta(hours=36), **params))
        self.assertEqual(combined, duration)
        count_tighter = next(rolling_origin_splits(rows, embargo_origins=1,
                                                   embargo_duration=timedelta(hours=6), **params))
        self.assertEqual(count_tighter, count)
        self.assertEqual(combined.split.calibration_start, raw.split.calibration_start)
        self.assertEqual(combined.split.test_start, raw.split.test_start)
        self.assertEqual(combined.split.test, raw.split.test)

    def test_removed_earliest_calibration_group_never_moves_training_cutoff(self):
        rows = list(self.rows())
        rows[0] = dataclasses.replace(rows[0], label_available_at=day(6))
        rows[5] = dataclasses.replace(rows[5], label_available_at=day(9))
        fold = next(rolling_origin_splits(rows, train_origins=5, calibration_origins=4,
                                         test_origins=2, embargo_origins=1))
        self.assertEqual([s.sample_id for s in fold.embargoed], ["1", "5", "6", "9"])
        self.assertEqual([s.sample_id for s in fold.split.train], ["2", "3", "4"])
        self.assertEqual([s.sample_id for s in fold.split.calibration], ["7", "8"])
        self.assertEqual(fold.split.calibration_start, "2025-01-06T00:00:00.000000Z")

    def test_rolling_rejects_overlap_bad_types_and_degenerate_folds(self):
        rows = self.rows()
        params = dict(train_origins=5, calibration_origins=4, test_origins=2)
        for override in ({"step_origins": 1}, {"step_origins": True}, {"train_origins": 0},
                         {"calibration_origins": 10}, {"test_origins": True}, {"expanding": 1},
                         {"embargo_origins": 4}, {"embargo_origins": True}, {"embargo_duration": 0},
                         {"embargo_duration": timedelta(days=-1)}, {"embargo_duration": timedelta(days=999999999)}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                tuple(rolling_origin_splits(rows, **dict(params, **override)))
        for bad in ([], [rows[0]], [*rows, rows[0]], [*rows[:-1], object()]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tuple(rolling_origin_splits(bad, **params))
        all_late = [dataclasses.replace(s, label_available_at=day(7))
                    if int(s.sample_id) < 6 else s for s in rows]
        with self.assertRaisesRegex(ValueError, "retained folds"):
            tuple(rolling_origin_splits(all_late, **params))
