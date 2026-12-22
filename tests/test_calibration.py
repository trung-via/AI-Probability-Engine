import dataclasses
import unittest
from unittest.mock import patch

from test_validation import day, fixture, sample, split_fixture
from ape.calibration import (
    fit_calibrator, calibration_diagnostics, fit_isotonic_calibrator,
    fit_platt_calibrator, evaluate_calibration,
)
from ape.validation import chronological_split

class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.split = split_fixture()
        self.rows = [("ca2",1,1),("ca1",0,0)]

    def test_fixed_bins_and_fallback(self):
        model = fit_calibrator(self.split,self.rows,bins=3)
        self.assertEqual(model.bin_counts,(1,0,1))
        self.assertEqual(model.bin_positive_counts,(0,0,1))
        self.assertEqual(model.bin_rates,(1/3,.5,2/3))
        self.assertEqual(model.predict(1),2/3)
        self.assertEqual(model.predict(.5),.5)
        self.assertEqual(model,fit_calibrator(self.split,reversed(self.rows),bins=3))

    def test_calibration_scores_reuse_math(self):
        model = fit_calibrator(self.split,self.rows,bins=3)
        result = calibration_diagnostics(self.split,self.rows,model,epsilon=1e-6)
        self.assertEqual(result["raw_brier"],0)
        self.assertAlmostEqual(result["calibrated_brier"],1/9)
        self.assertTrue(result["in_sample"])
        self.assertEqual(result["count"],2)

    def test_train_test_purged_and_duplicate_ids_rejected(self):
        for rows in [[("tr1",.1,0),("ca1",.2,0)],
                     [("te1",.1,0),("ca1",.2,0)],
                     [("ca3",.1,0),("ca1",.2,0)],
                     [("ca1",.1,0),("ca1",.2,0)],
                     self.rows[:1]]:
            with self.subTest(rows=rows):
                with self.assertRaises(ValueError):
                    fit_calibrator(self.split,rows)

    def test_numeric_bounds_and_model_mismatch(self):
        for rows, bins in [([("ca1",float("nan"),0),("ca2",.1,0)],2),
                           ([("ca1",.1,True),("ca2",.1,0)],2),
                           (self.rows,0),(self.rows,101)]:
            with self.assertRaises(ValueError):
                fit_calibrator(self.split,rows,bins=bins)
        model = fit_calibrator(self.split,self.rows,bins=3)
        with self.assertRaises(ValueError):
            model.predict(True)
        with self.assertRaises(ValueError):
            calibration_diagnostics(self.split,self.rows,
                                    dataclasses.replace(model,bin_rates=(0.,0.,0.)),epsilon=1e-6)
        with self.assertRaises(ValueError):
            calibration_diagnostics(self.split,[("ca1",0,1),("ca2",1,1)],model,epsilon=1e-6)


    def test_pava_groups_ties_by_count_and_constant_endpoints(self):
        split = chronological_split(fixture() + [sample("ca4", 5, 6), sample("ca5", 5, 6)],
                                    calibration_start=day(5), test_start=day(9))
        rows = [("ca1", .1, 1), ("ca2", .1, 0), ("ca4", .4, 0), ("ca5", .8, 1)]
        model = fit_isotonic_calibrator(split, rows)
        self.assertEqual(model, fit_isotonic_calibrator(split, reversed(rows)))
        self.assertEqual(model.calibration_ids, ("ca1", "ca2", "ca4", "ca5"))
        self.assertEqual(model.parameters, ((.1, .4, .8), (1/3, 1/3, 1.)))
        self.assertEqual([model.predict(p) for p in (0., .1, .3, .4, .8, 1.)],
                         [1/3, 1/3, 1/3, 1/3, 1., 1.])
        self.assertEqual(fit_isotonic_calibrator(self.split, [("ca1", .2, 1), ("ca2", .2, 1)]).predict(.0), 1.)

    def test_legacy_nonmonotonic_witness_remains_opt_in(self):
        extra = [sample("x" + str(i), 5, 6) for i in range(5)]
        split = chronological_split(fixture() + extra, calibration_start=day(5), test_start=day(9))
        ids = [s.sample_id for s in split.calibration]
        rows = [(i, p, y) for i, (p, y) in zip(ids, [(.65, 1)] * 2 + [(.75, 0)] + [(.85, 0)] * 4)]
        old = fit_calibrator(split, rows)
        new = fit_isotonic_calibrator(split, rows)
        self.assertEqual([old.predict(p) for p in (.65, .75, .85)], [.75, 1/3, 1/6])
        self.assertEqual([new.predict(p) for p in (0., .65, .75, .85, 1.)], [2/7] * 5)

    def test_platt_monotone_and_constrained_slope_zero(self):
        model = fit_platt_calibrator(self.split, self.rows, epsilon=1e-7, penalty=.1)
        self.assertGreater(model.parameters[-1], 0.)
        predicted = [model.predict(p) for p in (0., .01, .5, .99, 1.)]
        self.assertEqual(predicted, sorted(predicted))
        self.assertEqual(model, fit_platt_calibrator(self.split, reversed(self.rows), epsilon=1e-7, penalty=.1))
        self.assertNotEqual(model.fit_digest, fit_platt_calibrator(self.split, self.rows).fit_digest)
        for rows in ([("ca1", .1, 1), ("ca2", .9, 0)],
                     [("ca1", .5, 1), ("ca2", .5, 0)]):
            with self.subTest(rows=rows):
                fallback = fit_platt_calibrator(self.split, rows)
                self.assertEqual(fallback.parameters[-1], 0.)
                self.assertEqual([fallback.predict(0.), fallback.predict(.4), fallback.predict(1.)], [.5] * 3)
        for kwargs in ({"epsilon": True}, {"epsilon": 1e-20}, {"penalty": 0.}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                fit_platt_calibrator(self.split, self.rows, **kwargs)
        with self.assertRaisesRegex(ValueError, "mixed"):
            fit_platt_calibrator(self.split, [("ca1", .1, 0), ("ca2", .2, 0)])

    def test_intercept_only_preserves_logit_slope_and_matches_prevalence(self):
        rows = [("ca1", .1, 0), ("ca2", .6, 1)]
        model = fit_platt_calibrator(self.split, rows, mode="intercept_only")
        self.assertEqual(model.method, "intercept_only")
        self.assertEqual(model.parameters[-1], 1.)
        a, b = [model.predict(p) for p in (.1, .6)]
        self.assertGreater(a, .1)
        self.assertGreater(b, .6)
        self.assertAlmostEqual((a + b) / 2, .5, delta=1e-9)
        self.assertAlmostEqual((b / (1 - b)) / (a / (1 - a)), 13.5)
        with self.assertRaisesRegex(ValueError, "unsupported Platt mode"):
            fit_platt_calibrator(self.split, rows, mode=[])

    def test_intercept_only_smallest_clip_with_extreme_offsets(self):
        epsilon = 2**-53
        for a in (0., epsilon, .01, .5, .99, 1.):
            for b in (0., epsilon, .01, .5, .99, 1.):
                with self.subTest(a=a, b=b):
                    model = fit_platt_calibrator(self.split, [("ca1", a, 0), ("ca2", b, 1)],
                                                mode="intercept_only", epsilon=epsilon)
                    self.assertAlmostEqual((model.predict(a) + model.predict(b)) / 2, .5, delta=1e-9)
        four = chronological_split(fixture() + [sample("m1", 5, 6), sample("m2", 5, 6)],
                                   calibration_start=day(5), test_start=day(9))
        four_rows = [(s.sample_id, p, y) for s, (p, y) in zip(four.calibration, [(0., 0), (1., 1), (1., 0), (1., 1)])]
        model = fit_platt_calibrator(four, four_rows, mode="intercept_only", epsilon=epsilon)
        self.assertAlmostEqual(sum(model.predict(p) for _, p, _ in four_rows) / 4, .5, delta=1e-9)
        extra = [sample("x" + str(i), 5, 6) for i in range(99)]
        split = chronological_split(fixture() + extra, calibration_start=day(5), test_start=day(9))
        ids = [s.sample_id for s in split.calibration]
        rows = [(i, float(j < 98), int(j == 0)) for j, i in enumerate(ids)]
        model = fit_platt_calibrator(split, rows, mode="intercept_only", epsilon=epsilon)
        self.assertAlmostEqual(sum(model.predict(p) for _, p, _ in rows) / len(rows), 1 / len(rows), delta=1e-9)

    def test_out_of_sample_evaluation_never_refits(self):
        models = (fit_isotonic_calibrator(self.split, self.rows), fit_platt_calibrator(self.split, self.rows),
                  fit_platt_calibrator(self.split, self.rows, mode="intercept_only"))
        rows = [("te1", .1, 0), ("te2", .9, 1)]
        for model in models:
            with self.subTest(method=model.method), patch("ape.logistic.fit_logistic", side_effect=AssertionError("refit")):
                result = evaluate_calibration(self.split, rows, model, epsilon=1e-6, bins=2)
                self.assertEqual(result, evaluate_calibration(self.split, reversed(rows), model, epsilon=1e-6, bins=2))
                self.assertFalse(result["in_sample"])
                self.assertEqual(result["count"], 2)
                self.assertEqual(result["fit_digest"], model.fit_digest)
                self.assertAlmostEqual(result["raw_brier"], .01)
                self.assertAlmostEqual(result["calibrated_brier"], result["calibrated_reliability"]["raw_brier"])
                self.assertTrue(result["raw_reliability"]["small_sample_warning"])
                self.assertEqual(result["raw_reliability"]["effective_bins"], 2)

    def test_new_folds_and_tampered_models_are_rejected(self):
        model = fit_isotonic_calibrator(self.split, self.rows)
        expected = [("te1", .1, 0), ("te2", .9, 1)]
        for bad in (self.rows, expected[:1], expected * 2, [expected[0], ("ca1", .3, 1)],
                    [expected[0], ("ca3", .3, 1)], [expected[0], ("tr1", .3, 1)],
                    [expected[0], ("te2", float("nan"), 1)], [expected[0], ("te2", .2, True)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate_calibration(self.split, bad, model)
        for fit in (fit_isotonic_calibrator, fit_platt_calibrator):
            for bad in (expected, [self.rows[0], ("ca3", .3, 1)], [self.rows[0], self.rows[0]], [self.rows[0]]):
                with self.subTest(fit=fit, bad=bad), self.assertRaises(ValueError):
                    fit(self.split, bad)
        for key, value in (("parameters", ((0., 1.), (.9, .1))),
                           ("parameters", ((0., 1.), (.1, .9))),
                           ("calibration_ids", ("ca1", "te2")), ("fit_digest", "a" * 64)):
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    dataclasses.replace(model, **{key: value})
                bad = dataclasses.replace(model)
                object.__setattr__(bad, key, value)
                with self.assertRaises(ValueError):
                    evaluate_calibration(self.split, expected, bad)
        other = chronological_split(fixture() + [sample("extra", 1, 2)],
                                    calibration_start=day(5), test_start=day(9))
        with self.assertRaisesRegex(ValueError, "split mismatch"):
            evaluate_calibration(other, expected, model)

if __name__ == "__main__":
    unittest.main()
