import itertools
import random
import unittest
from unittest.mock import patch

from tools import g05_exploratory_formula as controls


class FormulaWholeSearchTests(unittest.TestCase):
    def test_rule_catalog_unique_on_entire_joint_design_support(self):
        support = tuple(itertools.product(itertools.product((0, 1), repeat=4), range(16)))
        predictions = {tuple(controls._vote(rule, x, time) for x, time in support)
                       for rule in controls.RULES}
        self.assertEqual(len(predictions), len(controls.RULES))
        self.assertEqual(len(predictions), 24)

    def test_calendar_offset_and_nonlinear_table(self):
        planted = controls.RULES.index(("wave", 8, 1, 1))
        observed = list(controls._rows(random.Random(0), 7, 3, planted, 1.0))
        self.assertEqual([y for _, y in observed], [1, 1, 1])
        shifted = list(controls._rows(random.Random(0), 2, 3, planted, 1.0))
        self.assertEqual([y for _, y in shifted], [1, 0, 0])
        self.assertEqual([controls._vote(("xor", 0, 1, 1), x, 0)
                          for x in [(0, 0), (0, 1), (1, 0), (1, 1)]], [0, 1, 1, 0])

    def test_whole_search_once_and_locked_evaluation(self):
        with patch.object(controls, "_search", wraps=controls._search) as search, \
             patch.object(controls.iid, "_evaluate", wraps=controls.iid._evaluate) as evaluate, \
             patch.object(controls, "_rows", wraps=controls._rows) as rows:
            report = controls._run(3, controls.SEED)
        self.assertEqual(search.call_count, 9)
        self.assertEqual(evaluate.call_count, 9)
        self.assertEqual([(c.args[1], c.args[2]) for c in rows.call_args_list],
                         [(0, 128), (128, 128)] * 9)
        trials = [t for group in report["results"].values() for t in group["trials"]]
        self.assertEqual([c.args[1] for c in evaluate.call_args_list],
                         [(t["selected_index"], 1) for t in trials])
        self.assertTrue(all(len(t["research_agreements"]) == 24 for t in trials))
        self.assertEqual(report, controls._run(3, controls.SEED))
        self.assertFalse(report["formal_acceptance_evaluated"])
        self.assertEqual(report["g05"], "WAIT")

    def test_wrong_selection_is_not_correct_detection(self):
        with patch.object(controls.iid, "_evaluate", return_value={"discovery": True}):
            with patch.object(controls, "_search", return_value=(23, [0] * 24)):
                result = controls._run(2, controls.SEED)["results"]
        for key in ("planted_xor", "planted_wave"):
            self.assertEqual(result[key]["correct_rule_detection"]["count"], 0)
            self.assertEqual(result[key]["non_target_discovery"]["count"], 2)
        self.assertNotIn("correct_rule_detection", result["null"])
