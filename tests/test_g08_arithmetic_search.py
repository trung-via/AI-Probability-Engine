import contextlib
import io
import json
import unittest
from unittest.mock import patch

from tools import g08_arithmetic_search as search


class ExploratoryArithmeticSearchTests(unittest.TestCase):
    def test_planted_interaction_is_discovered_and_frozen(self):
        fit = search._control_rows("planted", 20261224, 64)
        held = search._control_rows("planted", 20261225, 32)
        report = search.discover(fit, held)
        self.assertEqual(report["research_status"], "SELECTED_ON_RESEARCH")
        selected = next(t for t in report["attempts"] if t["candidate_sha256"] ==
                        report["frozen_candidate"]["selected"])
        self.assertEqual(selected["basis"], ["mul", ["var", "x0"], ["var", "x1"]])
        self.assertLess(report["held"]["candidate_mse"], 1e-25)
        self.assertEqual(len(report["attempts"]), 11)
        self.assertEqual(sum(report["counts"].values()), 11)
        self.assertFalse(report["scientific_acceptance_evaluated"])
        self.assertEqual(report["g08"], "WAIT")

    def test_change_held_outcomes_cannot_change_research_selection(self):
        fit = search._control_rows("planted", 20261224, 64)
        held = search._control_rows("planted", 20261225, 32)
        with patch.object(search, "_evaluate_held", wraps=search._evaluate_held) as score:
            one = search.discover(fit, held)
        self.assertEqual(score.call_count, 1)
        two = search.discover(fit, [(x, y, -label) for x, y, label in held])
        self.assertEqual(one["frozen_sha256"], two["frozen_sha256"])
        self.assertEqual(one["attempts"], two["attempts"])
        self.assertEqual(two["held"]["status"], "NO_HELD_IMPROVEMENT")

    def test_invalid_public_partition_stops_before_search_or_held_scoring(self):
        valid = [(1, 1, 1), (2, 2, 2)]
        invalid = [
            None, [], [(1, 1, 1)],
            [valid[0]] * (search.MAX_ROWS + 1),
            [(1, 1), valid[1]], [(1, True, 1), valid[1]],
            [(1, 1, float("nan")), valid[1]],
            [(1, float("inf"), 1), valid[1]],
            [(1, 1, search.ROW_MAGNITUDE + 1), valid[1]],
        ]
        for partition in ("research", "held"):
            for rows in invalid:
                with self.subTest(partition=partition, rows=repr(rows)[:80]):
                    pair = (rows, valid) if partition == "research" else (valid, rows)
                    with patch.object(search, "_fit_search", wraps=search._fit_search) as fit, \
                         patch.object(search, "_evaluate_held", wraps=search._evaluate_held) as score:
                        with self.assertRaises(ValueError):
                            search.discover(*pair)
                        fit.assert_not_called()
                        score.assert_not_called()

    def test_exact_duplicate_and_degenerate_attempts_are_accounted(self):
        rows = [(i, 0, i) for i in range(1, 8)]
        basis = ["var", "x0"]
        with patch.object(search, "_catalog", return_value=[basis, basis, ["var", "x1"],
                           ["div", ["var", "x0"], ["var", "x1"]]]):
            report = search.discover(rows, rows)
        self.assertEqual(report["counts"], {"scored": 2, "rejected": 2, "duplicate": 1})
        self.assertEqual([t.get("reason") for t in report["attempts"][2:]],
                         ["EXACT_FORMULA_ID", "DEGENERATE_BASIS", "INVALID_BASIS_DOMAIN"])

    def test_held_domain_failure_is_retained_no_fallback(self):
        fit = [(i, j, i/j) for i in range(1, 8) for j in range(1, 5)]
        held = [(1, 0, 0), (2, 1, 2)]
        basis = ["div", ["var", "x0"], ["var", "x1"]]
        with patch.object(search, "_catalog", return_value=[basis, ["var", "x0"]]):
            report = search.discover(fit, held)
        self.assertIsNotNone(report["frozen_candidate"]["selected"])
        self.assertEqual(report["held"]["status"], "SELECTED_EXPRESSION_INVALID_ON_HELD_ROWS")
        self.assertIsNone(report["held"]["candidate_mse"])

    def test_null_can_remain_unselected_and_constant_stops(self):
        null = search.discover(search._control_rows("null", 20261224, 64),
                               search._control_rows("null", 20261225, 32))
        self.assertIsNone(null["frozen_candidate"]["selected"])
        self.assertEqual(null["held"]["status"], "NO_SELECTED_CANDIDATE")
        rows = [(i, i, 1) for i in range(2)]
        self.assertEqual(search.discover(rows, rows)["research_status"], "NO_RESEARCH_VARIATION")

    def test_only_cli_generated_rows_have_public_control_provenance(self):
        rows = [(0, 0, 1), (1, 1, 2)]
        report = search.discover(rows, rows)
        self.assertEqual(report["evidence_type"],
                         "CALLER_SUPPLIED_PROVENANCE_UNVERIFIED_EXPLORATORY_ONLY")
        self.assertEqual(report["config"]["actual_partition_rows"], [2, 2])
        self.assertNotIn("seeds", report["config"])
        self.assertNotIn("public_generator", report)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            search.main()
        generated = json.loads(output.getvalue())
        for case in ("planted", "null"):
            control = generated[case]
            self.assertEqual(control["evidence_type"], "PUBLIC_SYNTHETIC_EXPLORATORY_ONLY")
            self.assertEqual(control["public_generator"],
                             {"case": case, "seeds": [20261224, 20261225],
                              "nominal_partition_rows": [64, 32]})
            self.assertEqual(control["config"]["actual_partition_rows"], [64, 32])
