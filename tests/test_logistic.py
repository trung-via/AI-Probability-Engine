import math
import unittest

from ape.logistic import fit_logistic
from ape.mathematics import binary_brier, binary_log_loss


class LogisticTests(unittest.TestCase):
    def test_one_predictor_probabilities_and_symmetry(self):
        rows = [(-3,), (-2,), (-1,), (1,), (2,), (3,)]
        y = [0, 0, 0, 1, 1, 1]
        model = fit_logistic(rows, y)
        pred = [model.predict(row) for row in rows]
        self.assertEqual(pred, sorted(pred))
        self.assertAlmostEqual(model.predict((0,)), .5)
        self.assertAlmostEqual(pred[0] + pred[-1], 1.0)
        self.assertLess(binary_brier(pred, y), .25)
        self.assertLess(binary_log_loss(pred, y, epsilon=1e-12), .6932)
        self.assertEqual(model, fit_logistic(rows, y))

    def test_two_predictors_and_train_only_scale(self):
        rows = [(-4, 1), (-2, -1), (1, -2), (2, 4), (3, 1), (4, -1)]
        model = fit_logistic(rows, [0, 0, 0, 1, 1, 1])
        center = model.center
        self.assertEqual(center, (2/3, 1/3))
        self.assertGreater(model.predict((3, 1)), model.predict((-3, 1)))
        _ = model.predict((1000, -1000))
        self.assertEqual(model.center, center)

    def test_reject_constant_labels_predictors_and_non_native_input(self):
        for rows, y in (([(1,), (2,)], [1, 1]), ([(1,), (1,)], [0, 1]),
                        ([(1,), (2,)], [False, 1]), ([(True,), (2,)], [0, 1]),
                        ([(float("inf"),), (2,)], [0, 1]), ([(0,) * 33, (1,) * 33], [0, 1])):
            with self.subTest(rows=rows, y=y), self.assertRaises(ValueError):
                fit_logistic(rows, y)
        with self.assertRaises(ValueError):
            fit_logistic([(0,), (1,)], [0, 1]).predict((0, 1))


    def test_rare_events_bounded_newton_and_independent_gradient(self):
        rows = [(i / 70.,) for i in range(400)]
        cases = [(rows, [int(i >= len(rows) - 4) for i in range(len(rows))]),
                 (rows, [int(i >= len(rows) - 2) for i in range(len(rows))])]
        for n, positives in ((500, 5), (400, 2)):
            cases.append(([(float(i % 5),) for i in range(n)], [int(i < positives) for i in range(n)]))
        for rows, y in cases:
            with self.subTest(n=len(rows), positives=sum(y)):
                result = fit_logistic(rows, y)
                self.assertLess(result.iterations, 25)
                self.assertLessEqual(self.gradient_norm(rows, y, result, .02), 1e-9)
                self.assertEqual(result, fit_logistic(rows, y))

    @staticmethod
    def gradient_norm(rows, labels, model, penalty):
        residuals = [model.predict(row) - y for row, y in zip(rows, labels)]
        gradients = [math.fsum(residuals) / len(rows)]
        for j, (mean, sd) in enumerate(zip(model.center, model.scale)):
            gradients.append(math.fsum((row[j] - mean) / sd * r for row, r in zip(rows, residuals))
                             / len(rows) + penalty * model.weights[j + 1])
        return max(map(abs, gradients))

    def test_three_and_32_collinear_predictors_and_penalty(self):
        y = [int(i >= 15) for i in range(30)]
        for dimension in (3, 32):
            rows = [tuple((j + 1) * i + (1e-5 if i % 2 and j % 2 else 0.)
                          for j in range(dimension)) for i in range(30)]
            model = fit_logistic(rows, y, penalty=.1)
            self.assertEqual(len(model.weights), dimension + 1)
            self.assertLess(model.iterations, 25)
            self.assertLessEqual(self.gradient_norm(rows, y, model, .1), 1e-9)
        small_penalty = fit_logistic([(-3,), (-1,), (1,), (3,)], [0, 0, 1, 1], penalty=.001)
        large_penalty = fit_logistic([(-3,), (-1,), (1,), (3,)], [0, 0, 1, 1], penalty=1.)
        self.assertGreater(small_penalty.weights[1], large_penalty.weights[1])
        for invalid in (0, True, math.nan, math.inf, -1, 1e-7, 1001, "0.02"):
            with self.subTest(penalty=invalid), self.assertRaises(ValueError):
                fit_logistic([(-1,), (1,)], [0, 1], penalty=invalid)

    def test_symmetric_objective_and_weights_against_independent_root(self):
        rows = [(-3,), (-2,), (-1,), (1,), (2,), (3,)]
        y = [0, 0, 0, 1, 1, 1]
        model = fit_logistic(rows, y)
        x = [1 / model.scale[0], 2 / model.scale[0], 3 / model.scale[0]]
        lo, hi = 0., 10.
        for _ in range(60):
            middle = (lo + hi) / 2
            derivative = .02 * middle - math.fsum(v / (1 + math.exp(middle * v)) for v in x) / 3
            if derivative < 0:
                lo = middle
            else:
                hi = middle
        expected = (lo + hi) / 2
        self.assertAlmostEqual(model.weights[0], 0., delta=1e-9)
        self.assertAlmostEqual(model.weights[1], expected, delta=1e-9)
        objective = lambda b: math.fsum(math.log1p(math.exp(-b * v)) for v in x) / 3 + .01 * b * b
        self.assertAlmostEqual(objective(model.weights[1]), objective(expected), delta=1e-9)
