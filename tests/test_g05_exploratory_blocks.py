import unittest
from unittest.mock import patch

from ape.mathematics import binary_brier
from tools import g05_exploratory_blocks as controls


class WholeSearchBlockTests(unittest.TestCase):
    def test_exact_tail_uses_blocks_despite_equal_row_weighting(self):
        rows = [((1, 0, 0, 0), 1)] * 18 + [((1, 0, 0, 0), 0)] * 14
        scored = controls._evaluate_blocks(rows, (0, 1))
        expanded_labels = [y for _, y in rows for _ in range(controls.ROWS_PER_BLOCK)]
        self.assertEqual(len(expanded_labels), 128)
        self.assertEqual(scored["selected_brier"], binary_brier([.6] * 128, expanded_labels))
        self.assertEqual(scored["block_agreements"], 18)
        self.assertEqual(scored["block_null_p"], controls.iid._null_tail(18, 32))
        self.assertNotEqual(scored["block_null_p"], controls.iid._null_tail(72, 128))
        self.assertNotIn("iid_null_p", scored)

    def test_reversal_does_not_refit(self):
        fit = [((1, 0, 0, 0), 1), ((0, 0, 0, 0), 0)] * 16
        shifted = [(x, 1-y) for x, y in fit]
        selected, _ = controls.iid._research_search(fit)
        self.assertEqual(selected, 0)
        scored = controls._evaluate_blocks(shifted, controls.iid.CANDIDATES[selected])
        self.assertFalse(scored["discovery"])
        self.assertGreater(scored["selected_brier"], scored["baseline_brier"])
        self.assertEqual(scored["block_null_p"], 1.0)

    def test_frozen_cases_each_repeat_full_search_once(self):
        with patch.object(controls.iid, "_research_search", wraps=controls.iid._research_search) as find:
            report = controls._run(2, controls.SEED)
        self.assertEqual(find.call_count, 6)
        self.assertTrue(all(len(call.args[0]) == 32 for call in find.call_args_list))
        self.assertEqual(report["config"]["tail_unit"], "INDEPENDENT_BLOCK")
        self.assertFalse(report["formal_acceptance_evaluated"])
        self.assertEqual(report["g05"], "WAIT")
        self.assertEqual(report, controls._run(2, controls.SEED))
        self.assertEqual(tuple(report["results"]), ("clustered_null", "persistent_strong", "reversal"))
        self.assertTrue(all(len(t["research_block_agreements"]) == 8
                            for group in report["results"].values() for t in group["trials"]))
        self.assertNotIn("correct_planted_detection", report["results"]["reversal"])

    def test_limits(self):
        for count, seed in ((True, 1), (0, 1), (201, 1), (1, -1), (1, True)):
            with self.subTest(count=count, seed=seed), self.assertRaises(ValueError):
                controls._run(count, seed)
