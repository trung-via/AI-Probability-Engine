import math
import unittest
from fractions import Fraction

from ape.mathematics import (
    choose_count, subset_marginal, overlap_pmf, binary_brier,
    multiclass_brier, binary_log_loss, brier_skill,
)


class MathematicsTests(unittest.TestCase):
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
