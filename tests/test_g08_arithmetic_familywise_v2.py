"""AUD05 v2 fixed-family source witnesses, not scientific gate evidence."""
import math
import random
import unittest
from unittest.mock import patch

from ape.core import fingerprint
from tools import g08_arithmetic_familywise_v2 as v2


def planted(seed, n, *, tiny=False):
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        x, y = rng.uniform(-1., 1.), rng.uniform(-1., 1.)
        if tiny:
            x, y = x * 1e-85, y * 1e-85
        rows.append((x, y, x * y))
    return rows


class ArithmeticFamilywiseV2Tests(unittest.TestCase):
    def setUp(self):
        self.research = planted(19, 64)
        self.held = planted(20, 32)

    def test_frozen_positive_single_held_pass_with_same_fixed_family(self):
        with patch.object(v2, "_held", wraps=v2._held) as held, \
                patch.object(v2, "holm_bonferroni", wraps=v2.holm_bonferroni) as holm:
            report = v2.discover(self.research, self.held, seed=9)
        held.assert_called_once()
        holm.assert_called_once()
        self.assertEqual(len(holm.call_args.args[0]), 9)
        self.assertEqual(len(report["attempts"]), 10)
        self.assertNotIn(["sub", ["var", "x1"], ["var", "x0"]], v2._catalog())
        selected = next(a for a in report["attempts"]
                        if a.get("candidate_sha256") == report["frozen_candidate"]["selected"])
        self.assertEqual(selected["basis"], ["mul", ["var", "x0"], ["var", "x1"]])
        self.assertEqual(selected["research_p"], 1/400)
        self.assertGreater(selected["research_r2"], .999999999)
        self.assertEqual(report["frozen_sha256"], fingerprint(report["frozen_candidate"]))
        self.assertEqual(report["held"]["status"], "HELD_IMPROVEMENT")
        self.assertEqual(report["g08"], "WAIT")
        self.assertFalse(report["scientific_acceptance_evaluated"])

    def test_tiny_scaled_variance_and_tiny_labels_do_not_disappear(self):
        research, held = planted(19, 64, tiny=True), planted(20, 32, tiny=True)
        self.assertEqual(v2.v1._mse([0.] * len(research), [r[2] for r in research]), 0.)
        report = v2.discover(research, held, seed=9)
        product = report["attempts"][4]
        self.assertEqual(product["basis"], ["mul", ["var", "x0"], ["var", "x1"]])
        self.assertEqual(product["status"], "SCORED")
        self.assertGreater(product["research_r2"], .999999999)
        self.assertGreater(report["attempts"][0]["research_mse"], 0.)
        self.assertLess(report["research_mse_scale"], 1e-169)
        self.assertEqual(report["held"]["status"], "HELD_IMPROVEMENT")
        self.assertEqual(report["frozen_candidate"]["selected"], product["candidate_sha256"])
        extrapolated = v2.discover(research, [(1., .5, .5)] * 2, seed=9)
        self.assertEqual(extrapolated["frozen_sha256"], report["frozen_sha256"])
        self.assertEqual(extrapolated["held"]["status"], "SELECTED_EXPRESSION_INVALID_ON_HELD_ROWS")
        self.assertIsNone(extrapolated["held"]["candidate_mse"])

    def test_held_labels_and_held_size_cannot_change_selection(self):
        original = v2.discover(self.research, self.held, seed=9)
        altered = v2.discover(self.research, [(x, y, -z) for x, y, z in self.held][:8], seed=9)
        self.assertEqual(original["attempts"], altered["attempts"])
        self.assertEqual(original["frozen_sha256"], altered["frozen_sha256"])
        self.assertNotEqual(original["held"], altered["held"])

    def test_shared_schedule_plus_one_independently(self):
        # Count exact integer block products with an independent sum; scaling
        # a candidate cannot change its count under the shared order schedule.
        matrix = ((6, 4, 1, 0, -1, -3), (1, 0, 0, 0, 0, 1), (1, 1, 1, 1, 0, 1),
                  (0, -1, 0, 2, 3, 0), (-1, 0, 0, -1, 1, 2), (1, 0, -2, 0, -3, 9))
        records = [{}, {}]
        twice = tuple(tuple(2 * x for x in row) for row in matrix)
        v2._permute([(records[0], matrix, 50.), (records[1], twice, 100.)], 6, 5)
        rng = random.Random(5)
        identity = abs(sum(matrix[i][i] for i in range(6)))
        count = 0
        order = list(range(6))
        for _ in range(399):
            rng.shuffle(order)
            count += abs(sum(matrix[i][j] for i, j in enumerate(order))) >= identity
        self.assertEqual(records[0], records[1])
        self.assertEqual(records[0]["permutation_exceedances"], count)
        self.assertEqual(records[0]["research_p"], (count + 1) / 400)

    def test_constant_bad_domain_and_ingress_keep_all_slots_fail_closed(self):
        constants = v2.discover([(x, y, 0.) for x, y, _ in self.research], self.held, seed=9)
        self.assertEqual(constants["research_status"], "NO_RESEARCH_VARIATION")
        self.assertEqual([a["research_p"] for a in constants["attempts"][1:]], [1.] * 9)
        zero_denominator = [(x, 0. if i == 0 else y, z) for i, (x, y, z) in enumerate(self.research)]
        result = v2.discover(zero_denominator, self.held, seed=9)
        division = result["attempts"][8]
        self.assertEqual(division["reason"], "INVALID_BASIS_DOMAIN")
        self.assertEqual(division["research_p"], 1.)
        for research, held, seed in ((self.research[:47], self.held, 1), (self.research[:49], self.held, 1),
                                     (self.research, [], 1), (self.research, [(math.nan, 1, 1)] * 2, 1),
                                     ([(1, math.inf, 1)] * 48, self.held, 1), (self.research, self.held, True)):
            with self.subTest(seed=seed, research_rows=len(research), held_rows=len(held)), \
                    patch.object(v2, "_fit", side_effect=AssertionError("fit attempted")), self.assertRaises(ValueError):
                v2.discover(research, held, seed=seed)
