import math
import sys
import unittest
from fractions import Fraction

from ape.mathematics import (
    choose_count, subset_marginal, overlap_pmf, binary_brier,
    multiclass_brier, binary_log_loss, brier_skill, quantile_forecast_metrics,
    pooled_empirical_quantiles,
)


class MathematicsTests(unittest.TestCase):

    def test_weighted_interval_score_exact_analytic(self):
        from ape.mathematics import weighted_interval_score
        q = (0.125, 0.5, 0.875)
        f = [[0, 2, 4]]
        # Central 75% interval, width 4, alpha=1/4.
        # At median: (1/8*4 + 1/2*0)/(3/2) = 1/3.
        self.assertEqual(weighted_interval_score(f, [2], quantiles=q), 1/3)
        for y in (-2, 6):
            self.assertEqual(weighted_interval_score(f, [y], quantiles=q), 3)
        for y in (0, 4):
            self.assertEqual(weighted_interval_score(f, [y], quantiles=q), 1)
        self.assertEqual(weighted_interval_score([[2, 2, 2]], [2], quantiles=q), 0)
        self.assertEqual(weighted_interval_score(f * 3, [2, -2, 6], quantiles=q), 19/9)

    def test_weighted_interval_score_pinball_and_winkler(self):
        from ape.mathematics import weighted_interval_score
        q = (0.0625, 0.25, 0.5, 0.75, 0.9375)
        f = [(-4, -1, 2, 3, 7), (-8, -2, 0, 4, 16), (1, 1, 1, 1, 1)]
        y = [-9, 19, 1]
        # Independent exact interval-penalty expression (all dyadic data).
        terms = []
        for row, value in zip(f, y):
            total = Fraction(abs(value - row[2]), 2)
            for i in range(2):
                lower, upper = row[i], row[-1-i]
                total += Fraction(q[i]) * (upper-lower)
                total += max(lower-value, 0) + max(value-upper, 0)
            terms.append(total)
        expected = float(sum(terms) / Fraction(len(f)*5, 2))
        self.assertEqual(weighted_interval_score(f, y, quantiles=q), expected)
        pinball = quantile_forecast_metrics(f, y, quantiles=q)["mean_pinball"]
        self.assertAlmostEqual(weighted_interval_score(f, y, quantiles=q), 2*pinball)
        # Common decimal complement uses binary64 levels, not exact decimal.
        q = (0.1, 0.5, 0.9)
        f = [[0, 2, 4]]
        self.assertAlmostEqual(weighted_interval_score(f, [-2], quantiles=q),
                               2*quantile_forecast_metrics(f, [-2], quantiles=q)["mean_pinball"])

    def test_weighted_interval_score_overflow(self):
        from ape.mathematics import weighted_interval_score
        maximum = sys.float_info.max
        q = (0.125, 0.5, 0.875)
        # Interval width alone exceeds binary64, WIS is still representable.
        self.assertEqual(weighted_interval_score([[-maximum, 0, maximum]], [0], quantiles=q),
                         maximum/6)
        # Multiple finite per-case terms overflow fsum; exact mean is finite.
        self.assertEqual(weighted_interval_score([[0, 0, 0]]*4, [maximum]*4, quantiles=q),
                         maximum)
        # The WIS itself is beyond the finite binary64 range.
        with self.assertRaises(ValueError):
            weighted_interval_score([[-maximum]*3], [maximum], quantiles=q)

    def test_weighted_interval_score_subnormal_round_once(self):
        from ape.mathematics import weighted_interval_score
        tiny = math.ulp(0.0)
        q = (0.4, 0.5, 0.6)
        # Each of the two nonzero products individually rounds to zero,
        # but their weighted mean is representable as the least subnormal.
        self.assertEqual(weighted_interval_score([[0, tiny, tiny]], [0], quantiles=q),
                         tiny)
        # Exact reference across subnormal, signed subnormal, adjacent
        # huge binary64 values, and overflow-prone differences in a batch.
        maximum = sys.float_info.max
        before = math.nextafter(maximum, 0.0)
        for f, y in (
            ([[0, tiny, tiny], [-tiny, -tiny, 0]], [0, 0]),
            ([[-tiny, 0, tiny]], [0]),
            ([[0, tiny, tiny], [before, maximum, maximum]], [0, before]),
            ([[0, tiny, tiny], [-maximum, 0, maximum]], [0, 0]),
            ([[0, tiny, tiny], [0, 0, 0]], [0, maximum]),
        ):
            exact = Fraction(0)
            for row, label in zip(f, y):
                for level, prediction in zip(q, row):
                    tau = Fraction(level)
                    error = Fraction(label) - Fraction(prediction)
                    exact += max(tau*error, (tau-1)*error)
            self.assertEqual(weighted_interval_score(f, y, quantiles=q),
                             float(exact / Fraction(3*len(f), 2)))
        # A nonzero weighted term can round to a zero final mean correctly.
        self.assertEqual(weighted_interval_score([[0, 0, tiny]], [0], quantiles=q), 0)

    def test_weighted_interval_score_rejects_bad_input(self):
        from ape.mathematics import weighted_interval_score
        q = (0.125, 0.5, 0.875)
        for levels in ((), (0.5,), (0.1, 0.9), (0.1, 0.5, 0.8),
                       (0.1, 0.4, 0.9), (0.5, 0.5, 0.5), (0, 0.5, 1),
                       (0.125, 0.5, math.nan), (False, 0.5, 0.875)):
            with self.subTest(levels=levels), self.assertRaises(ValueError):
                weighted_interval_score([[0, 2, 4]], [2], quantiles=levels)
        for f, y in (([], []), ([[0, 2, 4]], []), ([[0, 2]], [2]),
                     ([[2, 1, 4]], [2]), ([[0, 2, math.inf]], [2]),
                     ([[0, 2, 2**53+1]], [2]), ([[0, 2, 4]], [2**53+1]),
                     ([[0, 2, 4]], [False]), ([[0, 2, 4]], [math.nan])):
            with self.subTest(f=f, y=y), self.assertRaises(ValueError):
                weighted_interval_score(f, y, quantiles=q)

    def test_exact_lottery_combinatorics(self):
        self.assertEqual(choose_count(45, 6), 8145060)
        self.assertEqual(subset_marginal(45, 6), Fraction(2, 15))
        self.assertEqual(choose_count(10, 3), 120)
        self.assertEqual(subset_marginal(10, 3), Fraction(3, 10))
        self.assertEqual(Fraction(6 * 5, 45 * 44) - Fraction(2, 15) ** 2,
                         Fraction(-13, 4950))

    def test_overlap_distribution(self):
        for n, k in ((45, 6), (10, 3), (4, 3), (1, 1), (2, 0)):
            with self.subTest(n=n, k=k):
                pmf = overlap_pmf(n, k)
                self.assertEqual(sum(pmf), 1)
                self.assertEqual(sum(j * p for j, p in enumerate(pmf)), Fraction(k * k, n))
                self.assertTrue(all(isinstance(p, Fraction) and p >= 0 for p in pmf))
        self.assertEqual(overlap_pmf(4, 3), (0, 0, Fraction(3, 4), Fraction(1, 4)))

    def test_count_boundaries(self):
        self.assertEqual(choose_count(0, 0), 1)
        self.assertEqual(choose_count(2, 2), 1)
        self.assertEqual(subset_marginal(2, 0), 0)
        for fn, args in ((choose_count, (True, 1)), (choose_count, (2, True)),
                         (choose_count, (2, 3)), (choose_count, (-1, 0)),
                         (choose_count, (10_001, 1)), (subset_marginal, (0, 0)),
                         (overlap_pmf, (4, -1)), (overlap_pmf, (4.0, 2))):
            with self.subTest(fn=fn, args=args), self.assertRaises(ValueError):
                fn(*args)

    def test_binary_brier_examples(self):
        self.assertAlmostEqual(binary_brier([.2, .8], [0, 1]), .04)
        self.assertAlmostEqual(binary_brier([.1, .7, .9], [0, 1, 0]), 91 / 300)
        self.assertEqual(binary_brier([0, 1], [0, 1]), 0)
        self.assertEqual(binary_brier([1, 0], [0, 1]), 1)

    def test_multiclass_sum_not_class_average(self):
        self.assertEqual(multiclass_brier([[0, 1, 0]], [0]), 2)
        self.assertEqual(multiclass_brier([[0, 1, 0]], [1]), 0)
        self.assertAlmostEqual(multiclass_brier([[.5, .25, .25]], [0]), .375)
        self.assertAlmostEqual(multiclass_brier([[.5, .5], [0, 1]], [0, 0]), 1.25)

    def test_log_loss_clipping(self):
        eps = .01
        self.assertAlmostEqual(binary_log_loss([.5], [1], epsilon=eps), math.log(2))
        self.assertAlmostEqual(binary_log_loss([0, 1], [1, 0], epsilon=eps), -math.log(eps))
        self.assertAlmostEqual(binary_log_loss([0, 1], [0, 1], epsilon=eps),
                               -math.log1p(-eps))
        with self.assertRaises(TypeError):
            binary_log_loss([.5], [1])

    def test_log_loss_invalid_epsilon(self):
        for eps in (0, .5, 1, -1, True, float("nan"), float("inf"), 1e-100):
            with self.subTest(eps=eps), self.assertRaises(ValueError):
                binary_log_loss([.5], [1], epsilon=eps)

    def test_invalid_binary_inputs(self):
        for ps, ys in (([], []), ([.5], []), ([.5], [0, 1]),
                       ([True], [1]), ([.5], [True]), ([.5], [1.0]),
                       ([-.1], [1]), ([1.1], [1]), ([float("nan")], [1]),
                       ([float("inf")], [1]), ([10**1000], [0]),
                       ([".5"], [1]), ([.5], [-1]), ([.5], [2])):
            for fn in (binary_brier, lambda p,y: binary_log_loss(p,y,epsilon=.01)):
                with self.subTest(ps=ps, ys=ys), self.assertRaises(ValueError):
                    fn(ps, ys)

    def test_invalid_multiclass_inputs(self):
        for ps, ys in (([[.7, .4]], [0]), ([[0, 0]], [0]),
                       ([[1]], [0]), ([[.5, .5], [.2, .3, .5]], [0, 1]),
                       ([[.5, .5]], [2]), ([[.5, .5]], [True]),
                       ([[True, 0]], [0]), ([[float("nan"), .5]], [0]),
                       ([[1, 0]], []), ([[1.1, -.1]], [0]), ([[]], [0])):
            with self.subTest(ps=ps, ys=ys), self.assertRaises(ValueError):
                multiclass_brier(ps, ys)

    def test_brier_skill(self):
        self.assertAlmostEqual(brier_skill(.04, .25), .84)
        self.assertEqual(brier_skill(1, 1), 0)
        self.assertEqual(brier_skill(1, .5), -1)
        for a, b in ((0, 0), (1, 0), (-1, 1), (1, -1), (True, 1),
                     (float("inf"), 1), (1, float("nan")), (1e308, 1e-308)):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                brier_skill(a, b)


    def test_quantile_metrics_analytic(self):
        result = quantile_forecast_metrics([[-1, 1], [0, 2]], [-1, 3],
                                           quantiles=[.25, .75])
        self.assertEqual(result, {
            "count": 2, "quantiles": (.25, .75), "mean_pinball": .5,
            "by_quantile_pinball": (.375, .625),
            "quantile_observed": (.5, .5),
            "outer_interval_coverage": .5,
            "outer_interval_mean_width": 2.0,
            "outer_interval_nominal_mass": .5,
        })
        result = quantile_forecast_metrics(((-3, -1, 1),), (-2,),
                                           quantiles=(.1, .5, .8))
        self.assertAlmostEqual(result["mean_pinball"], (.1 + .5 + .6) / 3)
        for actual, expected in zip(result["by_quantile_pinball"], (.1, .5, .6)):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(result["quantile_observed"], (0., 1., 1.))
        self.assertEqual(result["outer_interval_coverage"], 1.)
        self.assertEqual(result["outer_interval_mean_width"], 4.)
        self.assertAlmostEqual(result["outer_interval_nominal_mass"], .7)

    def test_quantile_ties_and_inclusive_interval(self):
        result = quantile_forecast_metrics([(2, 2), (1, 3), (1, 3)],
                                           [2, 1, 3], quantiles=[.25, .75])
        self.assertEqual(result["outer_interval_coverage"], 1.)
        self.assertAlmostEqual(result["outer_interval_mean_width"], 4 / 3)
        self.assertEqual(result["quantile_observed"], (2 / 3, 1.))
        self.assertAlmostEqual(result["mean_pinball"], 1 / 6)
        zero = quantile_forecast_metrics([[2, 2]], [2], quantiles=[.25, .75])
        self.assertEqual(zero["mean_pinball"], 0.)
        self.assertEqual(zero["outer_interval_mean_width"], 0.)
        self.assertEqual(zero["quantile_observed"], (1., 1.))

    def test_quantile_invalid_levels(self):
        for q in (None, [], (), [.5], [0, .5], [.5, 1], [-1, .5],
                  [.8, .2], [.5, .5], [.2, True], [.2, "0.8"],
                  [.2, float("nan")], [.2, float("inf")], [.2, 10**1000],
                  {0.2, 0.8}, ".2,.8", [[.2], .8]):
            with self.subTest(q=q), self.assertRaises(ValueError):
                quantile_forecast_metrics([[0, 1]], [0], quantiles=q)

    def test_quantile_invalid_rows_and_outcomes(self):
        for ps, ys in (([], []), ([[0, 1]], []), ([], [0]),
                       ([[0, 1]], [0, 1]), ([[0, 1], [0]], [0, 1]),
                       ([[0, 1, 2]], [0]), ([[]], [0]), ([.5], [0]),
                       ([{0, 1}], [0]), ([[1, 0]], [0]),
                       ([[True, 1]], [0]), ([[0, float("nan")]], [0]),
                       ([[0, float("inf")]], [0]), ([[-float("inf"), 0]], [0]),
                       ([[0, 10**1000]], [0]), ([[0, "1"]], [0]),
                       ([[0, 1]], [True]), ([[0, 1]], [float("nan")]),
                       ([[0, 1]], [float("inf")]), ([[0, 1]], [10**1000]),
                       ([[0, 1]], ["0"]), ([[0, 1]], [[0]]),
                       (None, [0]), ([[0, 1]], None)):
            with self.subTest(ps=ps, ys=ys), self.assertRaises(ValueError):
                quantile_forecast_metrics(ps, ys, quantiles=[.25, .75])

    def test_quantile_overflow_finite_mean_and_nonrepresentable_outputs(self):
        # A single width or unweighted residual can overflow binary64 while
        # the requested weighted loss / average width is still finite.
        report = quantile_forecast_metrics([[-1e308, 1e308], [0, 0]], [0, 0],
                                           quantiles=[.25, .75])
        self.assertEqual(report["outer_interval_mean_width"], 1e308)
        self.assertEqual(report["mean_pinball"], 1.25e307)
        report = quantile_forecast_metrics([[-1e308, -1e308]] * 3, [1e308] * 3,
                                           quantiles=[.25, .5])
        self.assertTrue(math.isclose(report["mean_pinball"], 7.5e307, rel_tol=1e-15))
        self.assertEqual(report["outer_interval_mean_width"], 0.)
        for ps, ys, q in (([[-1e308, 1e308]], [0], [.25, .75]),
                          ([[-1e308, -1e308]], [1e308], [.25, .95])):
            with self.subTest(ps=ps, ys=ys, q=q), self.assertRaises(ValueError):
                quantile_forecast_metrics(ps, ys, quantiles=q)


    def test_quantile_exact_binary64_integer_inputs(self):
        # Non-representable integers must not round a crossing into a tie.
        for ps, ys in (([(2**53 + 1, 2**53)], [0]),
                       ([(2**53, 2**53 + 1)], [0]),
                       ([(0, 1)], [2**53 + 1]),
                       ([(-2**53 - 1, 0)], [0]),
                       ([(0, 1)], [-2**53 - 1])):
            with self.subTest(ps=ps, ys=ys), self.assertRaisesRegex(ValueError, "exact binary64"):
                quantile_forecast_metrics(ps, ys, quantiles=(.25, .75))
        report = quantile_forecast_metrics([(2**53, 2**53 + 2)], [2**53],
                                           quantiles=(.25, .75))
        self.assertEqual(report["outer_interval_mean_width"], 2.)
        self.assertEqual(report["outer_interval_coverage"], 1.)
        self.assertEqual(report["quantile_observed"], (1., 1.))
        report = quantile_forecast_metrics([(2**100, 2**100)], [2**100],
                                           quantiles=(.25, .75))
        self.assertEqual(report["mean_pinball"], 0.)
        self.assertEqual(report["outer_interval_mean_width"], 0.)

    def test_quantile_exact_maximum_mean_without_scaling_overflow(self):
        maximum = sys.float_info.max
        for count in (3, 6, 7, 9):
            with self.subTest(count=count):
                report = quantile_forecast_metrics([(0, maximum)] * count,
                                                   [0] * count, quantiles=(.25, .75))
                self.assertEqual(report["outer_interval_mean_width"], maximum)
                self.assertEqual(report["mean_pinball"], maximum / 8)
                # Both width and weighted opposing-sign residuals use the
                # same mean helper; the latter can also be exactly maximum.
                report = quantile_forecast_metrics([(-maximum, -maximum)] * count,
                                                   [maximum] * count, quantiles=(.25, .5))
                self.assertEqual(report["by_quantile_pinball"], (maximum / 2, maximum))
                self.assertEqual(report["outer_interval_mean_width"], 0.)
        # Genuine output overflow must still fail, not saturate to maximum.
        for ps, ys, levels in (([(-maximum, maximum)], [0], (.25, .75)),
                               ([(-maximum, -maximum)], [maximum], (.25, .75))):
            with self.subTest(ps=ps, ys=ys), self.assertRaises(ValueError):
                quantile_forecast_metrics(ps, ys, quantiles=levels)

    def test_pooled_quantiles_multiplicity_and_order(self):
        self.assertEqual(pooled_empirical_quantiles(
            [0, 10], [[2, 4], [6, 8]], quantiles=[.75, 0, .25, 1, .5, .25]),
            (8.5, 0., 1.5, 10., 5., 1.5))
        self.assertEqual(pooled_empirical_quantiles(
            (0,), ((10,),), quantiles=(.25, .5)), (2.5, 5.))
        self.assertEqual(pooled_empirical_quantiles(
            [0], [[10], [10]], quantiles=(.25, .5)), (0., 5.))
        self.assertEqual(pooled_empirical_quantiles(
            [2, 2], [[2, 2], [2, 2]], quantiles=(0, .4, 1)), (2., 2., 2.))

    def test_pooled_quantiles_materialized_binary64_reference(self):
        from random import Random
        rng = Random(3902)
        for n in (1, 2, 5, 16):
            for k in (1, 2, 3, 19):
                for _ in range(9):
                    local = [rng.choice((-3., 1.7, rng.uniform(-50, 50)))
                             for _ in range(n)]
                    donors = [[rng.choice((-3., 1.7, rng.uniform(-50, 50)))
                               for _ in range(n)] for _ in range(k)]
                    levels = [1., math.nextafter(1., 0.), 0.,
                              math.nextafter(0., 1.), .1, .5, .9, .5,
                              rng.random(), rng.random()]
                    sample = sorted(local * k + [v for d in donors for v in d])
                    before = (local[:], [d[:] for d in donors], levels[:])
                    expected = []
                    for q in levels:
                        p = (len(sample) - 1) * q
                        i = int(p)
                        value = (sample[i] if i == len(sample) - 1 else
                                 sample[i] + (p - i) * (sample[i+1] - sample[i]))
                        expected.append(0. if value == 0 else value)
                    actual = pooled_empirical_quantiles(local, donors, quantiles=levels)
                    self.assertEqual(tuple(v.hex() for v in actual),
                                     tuple(v.hex() for v in expected))
                    self.assertEqual((local, donors, levels), before)

    def test_pooled_quantiles_extremes_and_signed_zero(self):
        maximum = sys.float_info.max
        self.assertEqual(pooled_empirical_quantiles(
            [-maximum], [[maximum]], quantiles=(0., .25, .5, .75, 1.)),
            (-maximum, -maximum/2, 0., maximum/2, maximum))
        self.assertEqual(pooled_empirical_quantiles(
            [maximum], [[maximum]], quantiles=(0., .5, 1.)),
            (maximum,) * 3)
        for own, peer in (([-0.], [[0.]]), ([0.], [[-0.]]), ([-0.], [[-0.]])):
            actual = pooled_empirical_quantiles(own, peer, quantiles=(0., .5, 1.))
            self.assertEqual(tuple(v.hex() for v in actual), (0.0.hex(),) * 3)
        self.assertEqual(pooled_empirical_quantiles(
            [2**53], [[2**53+2]], quantiles=(0, 1)), (float(2**53), float(2**53+2)))

    def test_pooled_quantiles_invalid_inputs(self):
        for own, peers in ((None, [[1]]), ([], [[1]]), ({1}, [[1]]),
                           ([1], []), ([1], None), ([1], [1]), ([1], [[]]),
                           ([1], [[1, 2]]), ([1, 2], [[1, 2], [0]]),
                           ([1], [[1], "bad"]), ([1], [[1], {1}])):
            with self.subTest(own=own, peers=peers), self.assertRaises(ValueError):
                pooled_empirical_quantiles(own, peers, quantiles=[.5])
        for bad in (True, "1", None, float("nan"), float("inf"),
                    -float("inf"), 2**53 + 1, 10**1000):
            for own, peers, qs in (([bad], [[1]], [.5]), ([1], [[bad]], [.5]),
                                   ([1], [[1]], [bad])):
                with self.subTest(own=own, peers=peers, qs=qs), self.assertRaises(ValueError):
                    pooled_empirical_quantiles(own, peers, quantiles=qs)
        for qs in (None, [], set(), ".5", [-.01], [1.01], [[.5]]):
            with self.subTest(qs=qs), self.assertRaises(ValueError):
                pooled_empirical_quantiles([1], [[1]], quantiles=qs)

    def test_pooled_quantiles_input_bounds(self):
        local = [0.] * 50_000
        self.assertEqual(pooled_empirical_quantiles(local, [local], quantiles=[.5]), (0.,))
        with self.assertRaisesRegex(ValueError, "residual count"):
            pooled_empirical_quantiles(local, [local, local], quantiles=[.5])
        with self.assertRaisesRegex(ValueError, "quantile count"):
            pooled_empirical_quantiles([0], [[0]], quantiles=[.5] * 100_001)
        self.assertEqual(pooled_empirical_quantiles(
            [0], [[1]], quantiles=[.5] * 100_000), (.5,) * 100_000)


class WeightedEmpiricalQuantileTests(unittest.TestCase):
    def test_equal_length_raw_is_legacy_bit_exact(self):
        import struct
        from ape.mathematics import pooled_empirical_quantiles, weighted_empirical_quantiles
        from sys import float_info

        local = [-float_info.max, -0.0, 1.0]
        donors = [[float_info.max, 2.0, 4.0], [0.0, -2.0, 3.0]]
        levels = [1.0, 0.1, 0.5, 0.0, 0.3333333333333333, 0.1]
        old = pooled_empirical_quantiles(local, donors, quantiles=levels)
        new = weighted_empirical_quantiles(local, donors, quantiles=levels, local_weight=0.5)
        self.assertEqual([struct.pack(">d", x) for x in old],
                         [struct.pack(">d", x) for x in new])

    def test_unequal_equal_donor_mass_matches_expanded_reference(self):
        from fractions import Fraction
        from ape.mathematics import weighted_empirical_quantiles

        # Minimal virtual masses: 4 for each local value, 6 for the
        # one-point donor, 3 for each of the two entries in the other.
        expanded = sorted([0]*4 + [1]*4 + [2]*4 + [9]*6 + [3]*3 + [4]*3)
        levels = [0.0, 0.1, 0.25, 0.5, 0.75, 1.0]
        expected = []
        for q in levels:
            position = Fraction.from_float(q) * (len(expanded) - 1)
            lo = int(position)
            hi = min(lo + 1, len(expanded) - 1)
            expected.append(float(expanded[lo] + (position - lo) *
                                  (expanded[hi] - expanded[lo])))
        actual = weighted_empirical_quantiles(
            [0, 1, 2], [[9], [3, 4]], quantiles=levels, local_weight=0.5)
        self.assertEqual(actual, tuple(expected))
        self.assertEqual(actual, tuple(sorted(actual)))
        self.assertEqual(weighted_empirical_quantiles(
            [0], [[4]], quantiles=[0.5], local_weight=0.75), (0.0,))

    def test_exact_anchor_positive_zero_translation_and_overflow(self):
        import math
        from ape.mathematics import weighted_empirical_quantiles
        from sys import float_info

        def f(local, donors, levels=(0.0, 0.25, 0.5, 0.75, 1.0)):
            return weighted_empirical_quantiles(
                local, donors, quantiles=levels, local_weight=0.5,
                preserve_local_median=True)

        result = f([0, 2, 8, 12], [[-32, -30], [1, 2, 5]])
        self.assertEqual(result, f([0, 2, 8, 12], [[96, 98], [-63, -62, -59]]))
        self.assertEqual(result[2], 5.0)
        self.assertEqual(result, tuple(sorted(result)))
        limit = float_info.max
        self.assertEqual(f([-limit, limit], [[-limit, limit]], (0.0, 0.5, 1.0)),
                         (-limit, 0.0, limit))
        self.assertEqual(math.copysign(1.0, f([-0.0], [[0]], (0.5,))[0]), 1.0)
        with self.assertRaisesRegex(ValueError, "finite binary64 range"):
            f([limit, limit], [[-limit, limit]], (1.0,))

    def test_subnormal_weight_and_bad_inputs(self):
        from ape.mathematics import weighted_empirical_quantiles

        sub = float.fromhex("0x0.0000000000001p-1022")
        self.assertEqual(weighted_empirical_quantiles(
            [-1], [[0, 2]], quantiles=[0.0, 0.5, 1.0], local_weight=sub),
            (-1.0, 0.0, 2.0))
        defaults = dict(local=[0], donors=[[1, 2]], quantiles=[0.5], local_weight=0.5)
        for key, alternatives in {
            "local": ([], [True], [float("inf")], [2**60+1]),
            "donors": ([], [[]], [[float("nan")]], [True]),
            "quantiles": ([], [True], [-0.1], [1.1], [float("inf")]),
            "local_weight": (0, 1, -0.1, 1.1, True, float("nan"), float("inf")),
            "preserve_local_median": (1, None, "yes"),
        }.items():
            for alternative in alternatives:
                with self.subTest(key=key, alternative=alternative):
                    with self.assertRaises(ValueError):
                        weighted_empirical_quantiles(**(defaults | {key: alternative}))


class EmpiricalEnergyScoreTests(unittest.TestCase):
    def test_analytic_point_and_two_members(self):
        from ape.mathematics import empirical_energy_score as es
        self.assertEqual(es([[3, 4]], [0, 0]), 5.0)
        self.assertEqual(es(((3, 4), (3, 4)), (3, 4)), 0.0)
        self.assertEqual(es([[0, 0], [3, 4]], [0, 0]), 1.25)
        self.assertEqual(es([[3, 0], [0, 4]], [0, 0]), 2.25)
        # Point error and empirical CRPS in one dimension.
        self.assertEqual(es([[0], [4]], [2]), 1.0)
        self.assertEqual(es([[0], [0], [4]], [0]), 4 / 9)

    def test_empirical_multiplicity_order_and_direct_formula(self):
        from ape.mathematics import empirical_energy_score as es
        members = [(-2, 3, 4), (1, 1, 3), (2, -4, 2), (1, 1, 3)]
        y = (1, 0, -2)
        m = len(members)
        # Independent full ordered-pair expression, including the diagonal.
        direct = (sum(math.dist(x, y) for x in members) / m
                  - sum(math.dist(x, z) for x in members for z in members)
                  / (2 * m * m))
        score = es(members, y)
        self.assertAlmostEqual(score, direct, places=13)
        self.assertEqual(score, es(list(reversed(members)), y))
        self.assertAlmostEqual(es(members * 2, y), score, places=13)
        self.assertNotEqual(es(members[:3], y), score)
        translated = [tuple(a + 32 for a in x) for x in members]
        self.assertEqual(es(translated, tuple(a + 32 for a in y)), score)
        self.assertAlmostEqual(es([tuple(2 * a for a in x) for x in members],
                                  tuple(2 * a for a in y)), 2 * score, places=13)

    def test_finite_extreme_scores_and_common_coordinate(self):
        from ape.mathematics import empirical_energy_score as es
        limit, tiny = sys.float_info.max, math.ulp(0.0)
        self.assertEqual(es([[limit]], [0]), limit)
        self.assertEqual(es([[-limit], [limit]], [limit]), limit / 2)
        self.assertEqual(es([[-limit], [limit]], [0]), limit / 2)
        # Never normalize based on an irrelevant huge common coordinate.
        self.assertEqual(es([[limit, tiny]], [limit, 0]), tiny)
        self.assertEqual(es([[limit, tiny]] * 3 + [[limit, 0]], [limit, 0]), tiny)
        adjacent = math.nextafter(limit, 0.0)
        self.assertEqual(es([[limit]], [adjacent]), limit - adjacent)
        with self.assertRaisesRegex(ValueError, "finite float range"):
            es([[-limit]], [limit])
        with self.assertRaisesRegex(ValueError, "finite float range"):
            es([[limit, limit]], [0, 0])

    def test_exact_overflow_boundary(self):
        from ape.mathematics import empirical_energy_score as es
        limit, ulp = sys.float_info.max, math.ulp(sys.float_info.max)
        # The exact score is limit - ulp/36. Rounded triangle arithmetic
        # previously generated a spurious overflow.
        self.assertEqual(es([[0.0], [ulp/4], [-ulp]], [limit]), limit)
        self.assertEqual(es([[-ulp/4]], [limit]), limit)
        with self.assertRaisesRegex(ValueError, "finite float range"):
            es([[-ulp/2]], [limit])
        with self.assertRaisesRegex(ValueError, "finite float range"):
            es([[-ulp]], [limit])
        # Same counterexample in a genuine multivariate API, plus an
        # irrational point norm straddling the binary64 overflow midpoint.
        self.assertEqual(es([[0, 0], [ulp/4, 0], [-ulp, 0]], [limit, 0]), limit)
        self.assertEqual(es([[limit, 2.0**996]], [0, 0]), limit)
        with self.assertRaisesRegex(ValueError, "finite float range"):
            es([[limit, 2.0**998]], [0, 0])
        # Both configurations round to the same intermediate distances in
        # binary64, and lie infinitesimally on opposite sides of the
        # overflow midpoint. A tiny lateral separation increases the
        # subtracted pair distance more than the added radial distance;
        # a shared lateral displacement increases only radial distances.
        delta = math.ulp(0.0)
        self.assertEqual(es([[0.0, 0.0], [2*ulp, delta]], [-limit, 0.0]),
                         limit)
        with self.assertRaisesRegex(ValueError, "outside finite float range"):
            es([[0.0, delta], [2*ulp, delta]], [-limit, 0.0])

    def test_invalid_geometry_coordinates_and_resource_bounds(self):
        from ape.mathematics import empirical_energy_score as es
        for members, y in (
            ([], [0]), ([[0]], []), ([[]], [0]), ([0], [0]),
            ([[0, 1], [0]], [0, 1]), ([[0]], [0, 1]),
            ([[True]], [0]), ([[0]], [False]), ([[float("nan")]], [0]),
            ([[0]], [float("inf")]), ([[2**60 + 1]], [0]),
            ([[0]], [2**60 + 1]), ([[10**400]], [0]), ([[0]], ["0"]),
        ):
            with self.subTest(members=members, outcome=y):
                with self.assertRaises(ValueError):
                    es(members, y)
        # Reject a work-budget overflow before performing any distance work.
        with self.assertRaisesRegex(ValueError, "energy pairwise work"):
            es([[0]] * 7000, [0])
        with self.assertRaisesRegex(ValueError, "energy input coordinates"):
            es([[0] * 50001], [0] * 50001)


class EmpiricalCRPSTests(unittest.TestCase):
    def test_analytic_threshold_multiplicity_and_nonmutation(self):
        from ape.mathematics import empirical_crps as crps
        xs = [4, 0, 0]
        self.assertEqual(crps(xs, 0), 4 / 9)
        self.assertEqual(xs, [4, 0, 0])
        self.assertEqual(crps(tuple(reversed(xs)), 0), 4 / 9)
        self.assertEqual(crps(xs * 2, 0), 4 / 9)
        self.assertEqual(crps([0, 4], 2), 1.0)
        self.assertEqual(crps([3], 8), 5.0)
        self.assertEqual(crps([0, 4], 0, upper_threshold=2), 0.5)
        self.assertEqual(crps([0, 4], 3, upper_threshold=2), 0.5)
        self.assertEqual(crps([0, 4], 3, upper_threshold=5), 0.0)
        self.assertEqual(math.copysign(1., crps([-0.], -0.)), 1.)

    def test_exact_independent_cdf_integration_and_legacy_parity(self):
        from ape.mathematics import empirical_crps as crps, empirical_energy_score
        import random
        rng = random.Random(12020261225)
        for _ in range(80):
            xs = [rng.randrange(-500, 501) / 8
                  for _ in range(rng.randint(1, 20))]
            y = rng.randrange(-500, 501) / 8
            for threshold in (None, rng.randrange(-200, 201) / 8):
                a = xs if threshold is None else [max(x, threshold) for x in xs]
                b = y if threshold is None else max(y, threshold)
                grid = sorted(set(map(Fraction, a)) | {Fraction(b)})
                expected = Fraction(0)
                for left, right in zip(grid, grid[1:]):
                    cdf = Fraction(sum(x <= left for x in a), len(a))
                    expected += (cdf - int(left >= b))**2 * (right-left)
                self.assertEqual(crps(xs, y, upper_threshold=threshold),
                                 float(expected))
                self.assertAlmostEqual(crps(xs, y, upper_threshold=threshold),
                                       empirical_energy_score([[x] for x in a], [b]),
                                       places=12)

    def test_exact_extreme_and_subnormal_scores(self):
        from ape.mathematics import empirical_crps as crps
        limit, tiny = sys.float_info.max, math.ulp(0.)
        ulp = math.ulp(limit)
        self.assertEqual(crps([0., ulp/4, -ulp], limit), limit)
        self.assertEqual(crps([-ulp/4], limit), limit)
        self.assertEqual(crps([-limit, limit], limit), limit/2)
        self.assertEqual(crps([limit], math.nextafter(limit, 0)), ulp)
        self.assertEqual(crps([tiny, tiny, tiny, 0.], 0), tiny)
        self.assertEqual(crps([tiny, 0.], 0), 0.0)
        self.assertEqual(crps([-limit], limit, upper_threshold=limit), 0.0)
        with self.assertRaisesRegex(ValueError, "outside finite float range"):
            crps([-ulp/2], limit)
        with self.assertRaisesRegex(ValueError, "outside finite float range"):
            crps([-limit], limit)

    def test_bound_and_invalid_inputs(self):
        from ape.mathematics import empirical_crps as crps
        for args in (
            ([], 0, None), ([True], 0, None), ([0], False, None),
            ([float("nan")], 0, None), ([0], float("inf"), None),
            ([0], 0, float("-inf")), ([0], 0, True),
            ([2**60+1], 0, None), ([0], 2**60+1, None), ([0], 0, 2**60+1),
            ({"a": 1}, 0, None), ([[1]], 0, None),
            ([float("nan")], 0, 100),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                crps(args[0], args[1], upper_threshold=args[2])
        self.assertEqual(crps([0] * 7000, 1), 1.0)
        self.assertEqual(crps([0] * 99999, 1), 1.0)
        with self.assertRaisesRegex(ValueError, "CRPS input rows"):
            crps([0] * 100000, 0)
