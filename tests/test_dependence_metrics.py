"""Deterministic AUD-02 reducer witnesses, no datasets or fitting."""
from fractions import Fraction
import math
from random import Random
import sys
import unittest

from ape.mathematics import (
    _percentile_interval, brier_decomposition, holm_bonferroni, paired_block_bootstrap, wilson_interval,
)


class DependenceMetricsTests(unittest.TestCase):
    def test_bootstrap_circular_and_partition_against_independent_row_reference(self):
        dates = ("2026-01-01", "2026-01-01", "2026-01-01", "2026-01-02",
                 "2026-01-03", "2026-01-04", "2026-01-04", "2026-01-05")
        row_groups = ((0, 1, 2), (3,), (4,), (5, 6), (7,))
        baseline = (2., 4., 3., 1., 2., 6., 2., 3.)
        candidate = (1., 2., 4., 0., 1., 4., 1., 0.)
        seed, replicates = 9, 241

        def interval(values):
            values = sorted(values)
            result = []
            for q in (.025, .975):
                rank = (len(values) - 1) * q
                lo, hi = math.floor(rank), math.ceil(rank)
                result.append(values[lo] * (1 - (rank - lo)) + values[hi] * (rank - lo))
            return result

        for method in ("circular", "partition"):
            with self.subTest(method=method):
                rng = Random(seed)
                diffs, relative, counts = [], [], []
                for _ in range(replicates):
                    if method == "circular":
                        positions = [(i + j) % 5 for i in (rng.randrange(5) for _ in range(3))
                                     for j in (0, 1)][:5]
                    else:
                        chunks = ((0, 1), (2, 3), (4,))
                        positions = [i for _ in range(3) for i in chunks[rng.randrange(3)]]
                    rows = [i for p in positions for i in row_groups[p]]
                    c = sum(candidate[i] for i in rows)
                    b = sum(baseline[i] for i in rows)
                    counts.append(len(rows))
                    diffs.append((c - b) / len(rows))
                    relative.append(1 - c / b)
                self.assertGreater(len(set(counts)), 1)
                report = paired_block_bootstrap(candidate, baseline, groups=dates, seed=seed,
                                               replicates=replicates, block_length=2, method=method)
                self.assertEqual((report["observations"], report["groups"], report["blocks_per_replicate"]), (8, 5, 3))
                self.assertEqual((report["method"], report["adverse_count"]), (method, 1))
                self.assertEqual(report["loss_difference"], (sum(candidate) - sum(baseline)) / 8)
                self.assertAlmostEqual(report["relative_improvement"], 1 - sum(candidate) / sum(baseline))
                for field, expected in (("loss_difference_ci95", interval(diffs)),
                                        ("relative_improvement_ci95", interval(relative))):
                    for a, b in zip(report[field], expected):
                        self.assertAlmostEqual(a, b)

    def test_bootstrap_within_date_reorder_and_deterministic_seed(self):
        groups = ["2026-01-01"] * 3 + ["2026-01-02"] * 2 + ["2026-01-03", "2026-01-04"]
        c = [1e16, 1., 1., 3., 0., 1., 1.]
        b = [1e16, 2., 2., 3., 1., 2., 3.]
        options = dict(block_length=2, replicates=128, seed=123, groups=groups)
        report = paired_block_bootstrap(c, b, **options)
        self.assertEqual(report, paired_block_bootstrap(c, b, **options))
        p = [2, 0, 1, 4, 3, 5, 6]
        self.assertEqual(report, paired_block_bootstrap([c[i] for i in p], [b[i] for i in p], **options))
        self.assertAlmostEqual(report["loss_difference"], -6 / 7)

    def test_bootstrap_avoids_cancellation_before_group_and_draw_means(self):
        options = dict(block_length=1, replicates=2, seed=0)
        for large, small in ((1e16, 1.), (1., 2**-54)):
            with self.subTest(large=large, small=small):
                report = paired_block_bootstrap([large, 0.], [small, large], **options)
                self.assertEqual(report["loss_difference"], -small / 2)
                relative = Fraction.from_float(small) / (Fraction.from_float(large) + Fraction.from_float(small))
                self.assertEqual(report["relative_improvement"], float(relative))
                self.assertLess(report["loss_difference_ci95"][1], 0.)
                self.assertGreater(report["relative_improvement_ci95"][0], 0.)
        with self.assertRaisesRegex(ValueError, "exact binary64"):
            paired_block_bootstrap([2**53 + 1, 0.], [0., 1.], **options)

    def test_bootstrap_percentile_interpolates_exactly_across_zero(self):
        lo, hi = -10_000_000_000_000_002, 390_000_000_000_000_064
        expected = Fraction(-7, 20)
        self.assertEqual(_percentile_interval([Fraction(lo), Fraction(hi)])[0], expected)
        self.assertEqual(float(lo) * .975 + float(hi) * .025, 0.)
        # Seed 3 gives two draws of the lower row, then two of the upper row.
        report = paired_block_bootstrap([0., hi], [-lo, 0.], block_length=1,
                                       replicates=2, seed=3)
        self.assertEqual(report["loss_difference_ci95"][0], float(expected))
        self.assertEqual(report["zero_baseline_replicates"], 1)
        self.assertIsNone(report["relative_improvement_ci95"])

    def test_bootstrap_zero_baseline_and_extreme_finite_means(self):
        options = dict(block_length=1, replicates=100, seed=3)
        c = [1., 0., 0., 0.]
        b = [0., 0., 0., 1.]
        report = paired_block_bootstrap(c, b, **options)
        self.assertEqual(report["relative_improvement"], 0.)
        self.assertGreater(report["zero_baseline_replicates"], 0)
        self.assertLess(report["zero_baseline_replicates"], 100)
        self.assertIsNone(report["relative_improvement_ci95"])
        totally_zero = paired_block_bootstrap(c, [0.] * 4, **options)
        self.assertEqual(totally_zero["zero_baseline_replicates"], 100)
        self.assertIsNone(totally_zero["relative_improvement"])
        self.assertIsNone(totally_zero["relative_improvement_ci95"])
        maximum = sys.float_info.max
        large = paired_block_bootstrap([0.] * 3, [maximum] * 3, **options)
        self.assertEqual(large["loss_difference"], -maximum)
        self.assertEqual(large["loss_difference_ci95"], (-maximum, -maximum))
        self.assertEqual(large["relative_improvement_ci95"], (1., 1.))
        with self.assertRaisesRegex(ValueError, "relative improvement"):
            paired_block_bootstrap([maximum] * 3, [math.ulp(0.)] * 3, **options)

    def test_bootstrap_historical_partition_size_fits_default_budget(self):
        report = paired_block_bootstrap([.25] * 999, [.5] * 999, block_length=14,
                                       seed=9, method="partition")
        self.assertEqual(report["blocks_per_replicate"], 72)
        self.assertEqual(report["replicates"], 2000)
        self.assertEqual(report["loss_difference_ci95"], (-.25, -.25))
        self.assertEqual(report["relative_improvement_ci95"], (.5, .5))

    def test_bootstrap_rejects_invalid_or_excess_work(self):
        base = dict(block_length=1, replicates=100, seed=3)
        for c, b in (([], []), ([1], [1]), ([1, 0], [0]), ([0, True], [1, 1]),
                     ([0, math.nan], [1, 1]), ([0, 1], [1, math.inf]), ([-1, 0], [1, 1])):
            with self.subTest(c=c, b=b), self.assertRaises(ValueError):
                paired_block_bootstrap(c, b, **base)
        for override in ({"block_length": 2}, {"block_length": True}, {"seed": -1}, {"seed": True},
                         {"replicates": 0}, {"replicates": 10_001}, {"method": []}, {"method": "iid"},
                         {"groups": ["2026-01-02"] * 2}, {"groups": ["20260101", "2026-01-02"]},
                         {"groups": ["2026-01-02", "2026-01-01"]}, {"groups": ["2026-01-01"]}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                paired_block_bootstrap([0, 1], [1, 1], **dict(base, **override))
        with self.assertRaisesRegex(ValueError, "chronologically"):
            paired_block_bootstrap([0, 1, 0], [1, 1, 1], groups=["2026-01-01", "2026-01-02", "2026-01-01"], **base)
        with self.assertRaisesRegex(ValueError, "work limit"):
            paired_block_bootstrap([0] * 20_001, [1] * 20_001, **dict(base, replicates=1000))

    def test_brier_ties_and_grouped_murphy_not_raw(self):
        p, y = [0., .5, .5, 1.], [1, 0, 1, 0]
        result = brier_decomposition(p, y, bins=2)
        self.assertEqual(result, brier_decomposition(p, [1, 1, 0, 0], bins=2))
        self.assertEqual(tuple(x["count"] for x in result["bins"]), (1, 3))
        self.assertEqual(result["raw_brier"], .625)
        self.assertNotEqual(result["raw_minus_grouped"], 0)
        self.assertAlmostEqual(result["grouped_brier"],
                               result["reliability"] - result["resolution"] + result["uncertainty"])
        self.assertAlmostEqual(result["raw_minus_grouped"], result["raw_brier"] - result["grouped_brier"])
        self.assertAlmostEqual(result["ece"], .5)
        self.assertEqual(result["mce"], 1)
        self.assertTrue(result["small_sample_warning"])

    def test_brier_bins_collapse_and_large_balanced_sample(self):
        collapsed = brier_decomposition([.25] * 1000, [0, 1] * 500)
        self.assertEqual((collapsed["requested_bins"], collapsed["effective_bins"]), (10, 1))
        self.assertTrue(collapsed["small_sample_warning"])
        self.assertEqual(collapsed["ece"], .25)
        balanced = brier_decomposition([p / 10 for p in range(10) for _ in range(100)], [0, 1] * 500)
        self.assertEqual(balanced["effective_bins"], 10)
        self.assertFalse(balanced["small_sample_warning"])
        self.assertEqual(tuple(x["count"] for x in balanced["bins"]), (100,) * 10)
        for p, y, bins in (([True], [1], 2), ([0], [False], 2), ([math.inf], [0], 2),
                           ([], [], 2), ([0], [0, 1], 2), ([0], [1], True), ([0], [1], 101)):
            with self.subTest(p=p, y=y, bins=bins), self.assertRaises(ValueError):
                brier_decomposition(p, y, bins=bins)

    def test_holm_original_order_stable_ties_and_boundaries(self):
        result = holm_bonferroni([.04, .01, .03, .01, .9])
        self.assertEqual(result["adjusted_p_values"], (.09, .05, .09, .05, .9))
        self.assertEqual(result["reject"], (False, True, False, True, False))
        self.assertEqual(holm_bonferroni([0, 1], alpha=.1),
                         {"adjusted_p_values": (0., 1.), "reject": (True, False)})
        for p, alpha in (([], .05), ([False], .05), ([math.nan], .05), ([-.1], .05),
                         ([1.1], .05), ([.2], True), ([.2], 0), ([.2], 1)):
            with self.subTest(p=p, alpha=alpha), self.assertRaises(ValueError):
                holm_bonferroni(p, alpha=alpha)

    def test_wilson_reference_and_integer_contract(self):
        low, high = wilson_interval(5, 10)
        self.assertAlmostEqual(low, .236593090512564)
        self.assertAlmostEqual(high, .763406909487436)
        self.assertEqual(wilson_interval(0, 10)[0], 0.)
        self.assertEqual(wilson_interval(10, 10)[1], 1.)
        self.assertAlmostEqual(wilson_interval(0, 10)[1], .2775327998628892)
        for x, n in ((True, 10), (1, True), (2, 1), (-1, 1), (0, 0), (0, 2**53), (.5, 1)):
            with self.subTest(x=x, n=n), self.assertRaises(ValueError):
                wilson_interval(x, n)
