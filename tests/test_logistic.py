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
                        ([(float("inf"),), (2,)], [0, 1]), ([(0, 0, 0), (1, 1, 1)], [0, 1])):
            with self.subTest(rows=rows, y=y), self.assertRaises(ValueError):
                fit_logistic(rows, y)
        with self.assertRaises(ValueError):
            fit_logistic([(0,), (1,)], [0, 1]).predict((0, 1))
