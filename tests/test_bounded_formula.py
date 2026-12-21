import math
import unittest

from ape.core import fingerprint
from ape.bounded_formula import MAX_DEPTH, MAX_MAGNITUDE, evaluate_expression


class BoundedFormulaTests(unittest.TestCase):
    def test_supported_prefix_arithmetic_and_complexity(self):
        expr = ["div", ["sub", ["mul", ["var", "x0"], ["const", 3]], ["neg", ["var", "x1"]]],
                ["add", ["const", 1], ["const", 2]]]
        out = evaluate_expression(expr, {"x0": 2, "x1": 3})
        self.assertEqual(out["value"], 3.0)
        self.assertEqual(out["complexity"], {"nodes": 10, "depth": 4, "distinct_variables": 2,
                                            "operator_counts": {"div": 1, "sub": 1, "mul": 1,
                                                                "neg": 1, "add": 1}})
        self.assertFalse(out["scientific_acceptance_evaluated"])
        self.assertEqual(out["g08"], "WAIT")

    def test_profile_fingerprint_is_syntax_not_algebra_or_binding(self):
        expr = ["add", ["var", "x0"], ["const", 1]]
        first = evaluate_expression(expr, {"x0": 4})
        later = evaluate_expression(["add", ["var", "x0"], ["const", 1.0]], {"x0": 5})
        self.assertEqual(first["expression_sha256"], later["expression_sha256"])
        self.assertNotEqual(first["value"], later["value"])
        self.assertEqual(first["expression_sha256"], fingerprint(
            {"profile": first["profile"], "expression": ["add", ["var", "x0"], ["const", 1.0]]}))
        reversed_args = evaluate_expression(["add", ["const", 1], ["var", "x0"]], {"x0": 4})
        self.assertNotEqual(first["expression_sha256"], reversed_args["expression_sha256"])
        self.assertEqual(evaluate_expression(["const", -0.0], {}), evaluate_expression(["const", 0], {}))

    def test_no_text_execution_undefined_variable_or_implicit_binding(self):
        class String(str):
            pass
        for expr in ("x0 + 1", ["call", "__import__", "os"], ["pow", ["const", 2], ["const", 8]],
                     ["add", ["const", 1]], ["var", "x8"], ["const", True], [String("const"), 1]):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                evaluate_expression(expr, {})
        for bindings in ({}, {"x1": 1}, {"x0": 1, "x1": 2}, {"x0": False}, {String("x0"): 1}):
            with self.subTest(bindings=bindings), self.assertRaises(ValueError):
                evaluate_expression(["var", "x0"], bindings)

    def test_depth_and_node_budgets_and_cycles(self):
        def tree(depth):
            return ["const", 1] if depth == 1 else ["add", tree(depth-1), tree(depth-1)]
        self.assertEqual(evaluate_expression(tree(6), {})["complexity"]["nodes"], 63)
        with self.assertRaisesRegex(ValueError, "bounds"):
            evaluate_expression(tree(7), {})
        deep = ["const", 1]
        for _ in range(MAX_DEPTH - 1):
            deep = ["neg", deep]
        self.assertEqual(evaluate_expression(deep, {})["complexity"]["depth"], MAX_DEPTH)
        cyclic = ["neg"]
        cyclic.append(cyclic)
        for node in (["neg", deep], cyclic):
            with self.assertRaisesRegex(ValueError, "bounds"):
                evaluate_expression(node, {})

    def test_numeric_boundary_no_silent_clamp_or_protected_zero(self):
        for bad in (math.nan, math.inf, -math.inf, 10**500, "1"):
            with self.subTest(bad=str(bad)[:30]), self.assertRaises(ValueError):
                evaluate_expression(["const", bad], {})
        for expr in (["div", ["const", 1], ["const", 0]],
                     ["div", ["const", MAX_MAGNITUDE], ["const", 5e-324]],
                     ["mul", ["const", MAX_MAGNITUDE], ["const", 10]],
                     ["mul", ["const", 0], ["mul", ["const", MAX_MAGNITUDE], ["const", 10]]]):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                evaluate_expression(expr, {})
