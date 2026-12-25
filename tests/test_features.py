"""Causal feature lineage and edge-case tests."""
import math
import unittest

from ape.features import FeatureRecord, FeatureSpec, asof_series, build_causal_features
from ape.validation import FeatureRevision, Sample, audit_features


def day(n):
    return f"2026-01-{n:02d}T00:00:00Z"


def record(event, available, rid, value, entity="A", feature="x"):
    return FeatureRecord(FeatureRevision(entity, feature, day(event), day(available), rid), value)


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.rows = [record(1, 1, "first", 2), record(3, 3, "base", 4),
                     record(3, 5, "late", 8), record(4, 4, "recent", 6),
                     record(6, 6, "future", 99)]
        self.sample = Sample("s", "A", day(4), day(5), day(6))
        self.spec = [FeatureSpec("latest", "x", "lag", 1),
                     FeatureSpec("prior", "x", "lag", 2),
                     FeatureSpec("change", "x", "lag_diff", 1, 3),
                     FeatureSpec("average", "x", "mean", 3),
                     FeatureSpec("median", "x", "median", 3),
                     FeatureSpec("sd", "x", "pstdev", 3)]

    def build(self, rows=None, **kw):
        return build_causal_features(self.sample, self.rows if rows is None else rows,
                                     self.spec, **kw)

    def test_operations_lineage_and_latest_revision(self):
        f, used, digest = self.build()
        self.assertEqual(f, {"latest": 6., "prior": 4., "change": 4., "average": 4.,
                             "median": 4., "sd": math.sqrt(8/3)})
        self.assertEqual([r.revision_id for r in used], ["first", "base", "recent"])
        self.assertEqual(digest, audit_features(self.sample, used, [r.revision for r in self.rows]))
        self.assertEqual(self.build(list(reversed(self.rows))), (f, used, digest))
        after = asof_series(self.rows, entity="A", feature="x", cutoff=day(5))
        self.assertEqual([v for _, v in after], [2., 8., 6.])

    def test_future_perturbations_and_offsets(self):
        f, used, d = self.build()
        changed = self.rows[:2] + [record(3, 7, "new-late", -100)] + self.rows[3:4]
        changed += [record(6, 9, "unseen", -200)]
        self.assertEqual(self.build(changed), (f, used, d))
        # Irregular dates, lag is rank not a calendar lag; no invented day 2.
        self.assertEqual(f["change"], 4.)

    def test_equal_publication_ambiguity_and_duplicate_key(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.build(self.rows + [record(3, 3, "tie", 10)])
        # Two revisions tied in the future do not enter the current series.
        self.assertEqual(self.build(self.rows + [record(3, 5, "future-tie", 11)]), self.build())
        with self.assertRaisesRegex(ValueError, "duplicate revision"):
            self.build(self.rows + [record(3, 6, "base", 3)])
        with self.assertRaises(ValueError):
            audit_features(self.sample, (self.rows[1].revision,),
                           [r.revision for r in self.rows + [record(3, 3, "tie", 9)]])

    def test_shared_entity_no_wildcard(self):
        external = record(4, 4, "external", 10, entity="B")
        spec = [FeatureSpec("external", "x", "lag", 1, entity="B")]
        with self.assertRaisesRegex(ValueError, "wrong-entity"):
            build_causal_features(self.sample, [external], spec)
        f, used, digest = build_causal_features(self.sample, [external], spec, shared_entities=("B",))
        self.assertEqual(f, {"external": 10.})
        self.assertEqual(digest, audit_features(self.sample, used, [external.revision], shared_entities=("B",)))
        for bad in (["B"], ("*",), ("B", "B")):
            with self.assertRaises(ValueError):
                build_causal_features(self.sample, [external], spec, shared_entities=bad)

    def test_insufficient_history_exact_used_union(self):
        specs = [FeatureSpec("absent", "x", "lag", 4), FeatureSpec("latest", "x", "lag", 1)]
        with self.assertRaisesRegex(ValueError, "insufficient"):
            build_causal_features(self.sample, self.rows, specs)
        f, used, digest = build_causal_features(self.sample, self.rows, specs, missing="none")
        self.assertEqual(f, {"absent": None, "latest": 6.})
        self.assertEqual(used, (self.rows[3].revision,))
        self.assertEqual(digest, audit_features(self.sample, used, [r.revision for r in self.rows]))

    def test_value_and_spec_validation(self):
        for value in (True, math.inf, math.nan, -math.inf, "1", 2**53+1, 10**1000):
            with self.subTest(value=value), self.assertRaises(ValueError):
                record(1, 1, "bad", value)
        self.assertEqual(math.copysign(1., record(1, 1, "zero", -0.0).value), 1.)
        self.assertEqual(record(1, 1, "exact", 2**53).value, float(2**53))
        for op, offset, other in (("x", 1, None), ("lag", True, None), ("lag", 0, None),
                                  ("lag", 10001, None), ("lag", 1, 2), ("lag_diff", 1, None)):
            with self.assertRaises(ValueError):
                FeatureSpec("n", "x", op, offset, other)
        with self.assertRaises(ValueError):
            record(3, 2, "invalid", 1)
        with self.assertRaises(ValueError):
            build_causal_features(self.sample, self.rows, [self.spec[0]]*2)

    def test_median_finite_extreme_and_subnormal(self):
        tiny = math.ulp(0.0)
        maximum = float.fromhex("0x1.fffffffffffffp+1023")
        cases = (
            ((1e308, 1e308), 1e308),
            ((-1e308, -1e308), -1e308),
            ((-maximum, maximum), 0.0),
            ((maximum, maximum), maximum),
            ((-maximum, -maximum), -maximum),
            ((tiny, tiny), tiny),
            ((-tiny, -tiny), -tiny),
            ((tiny, 0.0), 0.0),
            ((-tiny, tiny), 0.0),
            ((maximum, -maximum, tiny), tiny),
        )
        for values, expected in cases:
            with self.subTest(values=values):
                rows = [record(i+1, i+1, str(i), v) for i, v in enumerate(values)]
                spec = [FeatureSpec("md", "x", "median", len(values))]
                features, used, digest = build_causal_features(self.sample, rows, spec)
                self.assertEqual(features["md"], expected)
                if expected == 0:
                    self.assertEqual(math.copysign(1., features["md"]), 1.)
                self.assertEqual(digest, audit_features(
                    self.sample, used, [r.revision for r in rows]))

    def test_derived_nonfinite_fails(self):
        rows = [record(1, 1, "n", -1e308), record(2, 2, "p", 1e308)]
        with self.assertRaises(ValueError):
            build_causal_features(self.sample, rows, [FeatureSpec("diff", "x", "lag_diff", 1, 2)])
