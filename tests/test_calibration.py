import dataclasses
import unittest

from test_validation import split_fixture
from ape.calibration import fit_calibrator, calibration_diagnostics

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

if __name__ == "__main__":
    unittest.main()
