import math
import unittest
from unittest.mock import patch

from ape.core import fingerprint
from tools import g08_arithmetic_familywise as h
from tools import g08_arithmetic_search as v1


class G08FamilywiseTests(unittest.TestCase):
    def test_slope_p_reference_and_bounds(self):
        for r2 in (0., .001, .05, .25, .5, .95, .999, 1.):
            self.assertAlmostEqual(h.slope_p(r2, 4), 1 - math.sqrt(r2), places=12)
            self.assertAlmostEqual(h.slope_p(r2, 3),
                                   2 / math.pi * math.asin(math.sqrt(1 - r2)), places=12)
        self.assertAlmostEqual(h.slope_p(.05, 256), .000310994812521465, places=12)
        self.assertLess(h.slope_p(.05, 256), .05 / 10)
        for r2, n in ((float("nan"), 256), (float("inf"), 256), (1.01, 256),
                      (-.01, 256), (True, 256), (.05, 2), (.05, 257), (.05, 3.0)):
            with self.subTest(r2=r2, n=n), self.assertRaises(ValueError):
                h.slope_p(r2, n)

    def test_holm_full_family_and_first_failure(self):
        self.assertEqual(h._holm([.006] + [1.] * 9), [])
        self.assertEqual(h._holm([.004, .006, .0061] + [1.] * 7), [0])
        self.assertEqual(h._holm([.005, .005, .00625] + [1.] * 7), [0, 1, 2])
        with self.assertRaises(ValueError):
            h._holm([.004])

    def test_constant_and_invalid_family_slots(self):
        constant = h.discover([(1, 0, 2)] * 3, [(1, 0, 2)] * 2)
        self.assertEqual(constant["research_status"], "NO_RESEARCH_VARIATION")
        self.assertEqual(constant["counts"]["not_fit"], 10)
        self.assertTrue(all(t["research_p"] == 1 and not t["eligible"]
                            for t in constant["attempts"][1:]))
        rows = [(x, 0, x) for x in (-2, -1, 0, 1, 2)] * 10
        trials = h.discover(rows, rows)["attempts"][1:]
        self.assertEqual(len(trials), 10)
        self.assertEqual(trials[1]["reason"], "DEGENERATE_BASIS")
        self.assertEqual(trials[8]["reason"], "INVALID_BASIS_DOMAIN")
        self.assertEqual(trials[8]["research_p"], 1.)
        self.assertFalse(trials[8]["eligible"])

    def test_research_only_selection_differs_from_default_on_fixed_weak_fixture(self):
        # Exact orthogonal binary signal and noise; no RNG or new study trials.
        rows = [(x, y, x + 4 * z) for x in (-1, 1) for y in (-1, 1)
                for z in (-1, 1)] * 32
        self.assertIsNone(v1.discover(rows, rows[:8])["frozen_candidate"]["selected"])
        with patch.object(v1, "_evaluate_held", wraps=v1._evaluate_held) as score:
            report = h.discover(rows, rows[:8])
            score.assert_called_once()
        changed = h.discover(rows, [(x, y, -label) for x, y, label in rows[:8]])
        self.assertEqual(report["frozen_candidate"], changed["frozen_candidate"])
        self.assertEqual(report["attempts"], changed["attempts"])
        self.assertNotEqual(report["held"]["candidate_mse"], changed["held"]["candidate_mse"])
        self.assertEqual(report["frozen_sha256"], fingerprint(report["frozen_candidate"]))
        self.assertEqual(report["config"]["actual_partition_rows"], [256, 8])
        self.assertIn("PROVENANCE_UNVERIFIED", report["evidence_type"])
        self.assertEqual(report["g08"], "WAIT")
        selected = report["frozen_candidate"]["selected"]
        self.assertIsNotNone(selected)
        self.assertEqual(report["attempts"][1]["candidate_sha256"], selected)

    def test_invalid_public_partition_stops_before_search_or_held_scoring(self):
        valid = [(1, 1, 1), (2, 2, 2), (3, 3, 3)]
        invalid = [
            None, [], [(1, 1, 1)],
            [valid[0]] * (v1.MAX_ROWS + 1),
            [(1, 1), valid[1], valid[2]], [(1, True, 1), valid[1], valid[2]],
            [(1, 1, float("nan")), valid[1], valid[2]],
            [(1, float("inf"), 1), valid[1], valid[2]],
            [(1, 1, v1.ROW_MAGNITUDE + 1), valid[1], valid[2]],
        ]
        pairs = [(partition, rows) for partition in ("research", "held")
                 for rows in invalid] + [("research", valid[:2])]
        for partition, rows in pairs:
            with self.subTest(partition=partition, rows=repr(rows)[:80]):
                pair = (rows, valid) if partition == "research" else (valid, rows)
                with patch.object(v1, "_fit_search", wraps=v1._fit_search) as fit, \
                     patch.object(v1, "_evaluate_held", wraps=v1._evaluate_held) as score:
                    with self.assertRaises(ValueError):
                        h.discover(*pair)
                    fit.assert_not_called()
                    score.assert_not_called()

    def test_held_domain_failure_does_not_switch_candidate(self):
        rows = [(x, y, x / y) for x in (1, 2, 4, 8) for y in (.1, .5, 1, 2)] * 16
        report = h.discover(rows, [(1, 0, 0), (2, 1, 2)])
        trial = report["attempts"][9]
        self.assertEqual(trial["basis"][0], "div")
        self.assertEqual(report["frozen_candidate"]["selected"], trial["candidate_sha256"])
        self.assertEqual(report["held"]["status"], "SELECTED_EXPRESSION_INVALID_ON_HELD_ROWS")
        self.assertIsNone(report["held"]["candidate_mse"])

    def test_nonconstant_no_selection(self):
        rows = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)] * 4
        report = h.discover(rows, rows[:8])
        self.assertEqual(report["research_status"], "NO_RESEARCH_SELECTION")
        self.assertIsNone(report["frozen_candidate"]["selected"])
        self.assertEqual(report["held"]["status"], "NO_SELECTED_CANDIDATE")
        with self.assertRaises(ValueError):
            h.discover(rows[:2], rows[:8])
