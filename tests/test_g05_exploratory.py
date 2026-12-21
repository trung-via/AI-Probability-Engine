import unittest
from unittest.mock import patch

from tools import g05_exploratory as controls


class WholeSearchTests(unittest.TestCase):
    def test_one_whole_search_per_iteration_and_separate_evaluation(self):
        with patch.object(controls, "_research_search", wraps=controls._research_search) as search:
            result = controls._run(3, controls.SEED)
        self.assertEqual(search.call_count, 3 * len(controls.CONDITIONS))
        self.assertEqual(result["g05"], "WAIT")
        self.assertFalse(result["formal_acceptance_evaluated"])
        for group in result["results"].values():
            self.assertEqual([t["iteration"] for t in group["trials"]], [0, 1, 2])
            self.assertTrue(all(len(t["research_agreements"]) == 8 for t in group["trials"]))
        self.assertEqual(result, controls._run(3, controls.SEED))
        self.assertNotEqual(controls._stream(1, "null", 0, "research").getstate(),
                            controls._stream(1, "null", 0, "evaluation").getstate())
        self.assertNotEqual(controls._stream(1, "null", 0, "research").getstate(),
                            controls._stream(1, "strong", 0, "research").getstate())

    def test_fit_uses_only_research_and_breaks_ties_by_catalog_order(self):
        rows = (((1, 1, 1, 1), 1), ((0, 0, 0, 0), 0))
        selected, counts = controls._research_search(rows)
        self.assertEqual(selected, 0)
        self.assertEqual(counts, [2, 0] * 4)
        bad_evaluation = (((1, 1, 1, 1), 0),) * 128
        scored = controls._evaluate(bad_evaluation, controls.CANDIDATES[selected])
        self.assertEqual(scored["iid_null_p"], 1.0)
        self.assertFalse(scored["discovery"])

    def test_analytic_evaluation_and_no_forced_discovery(self):
        positive = (((1, 0, 0, 0), 1),) * 128
        result = controls._evaluate(positive, (0, 1))
        self.assertAlmostEqual(result["baseline_brier"], .25)
        self.assertAlmostEqual(result["selected_brier"], .16)
        self.assertEqual(result["iid_null_p"], 2**-128)
        self.assertTrue(result["discovery"])
        self.assertFalse(controls._evaluate(positive, (1, 1))["discovery"])

    def test_wilson_edges_and_exact_tail(self):
        self.assertEqual(controls._wilson(0, 200)["wilson_95"][0], 0.0)
        self.assertEqual(controls._wilson(200, 200)["wilson_95"][1], 1.0)
        self.assertAlmostEqual(controls._wilson(0, 200)["wilson_95"][1], .0188453, places=6)
        self.assertEqual(controls._null_tail(1, 2), .75)

    def test_fixed_run_budget_and_input_rejection(self):
        self.assertEqual(controls.REPETITIONS, 200)
        for rep, seed in ((0, 1), (201, 1), (True, 1), (1, -1), (1, 2**64), (1, True)):
            with self.subTest(rep=rep, seed=seed), self.assertRaises(ValueError):
                controls._run(rep, seed)
