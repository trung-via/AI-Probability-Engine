"""Bounded inert formula contract, not a symbolic search or forecast engine."""

import math

from .core import fingerprint

PROFILE = "APE.BoundedFormula.v1"
MAX_DEPTH = 8
MAX_NODES = 63
MAX_MAGNITUDE = 1e100
VARIABLES = frozenset(f"x{i}" for i in range(8))


def _number(value):
    if type(value) not in (int, float) or not -MAX_MAGNITUDE <= value <= MAX_MAGNITUDE:
        raise ValueError("bounded finite number required")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("bounded finite number required")
    return 0.0 if number == 0 else number


def _normalize(expression):
    nodes = 0
    depth_seen = 0
    variables = set()
    operators = {}

    def visit(node, depth):
        nonlocal nodes, depth_seen
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise ValueError("formula exceeds complexity bounds")
        depth_seen = max(depth_seen, depth)
        if type(node) is not list or not node or type(node[0]) is not str:
            raise ValueError("formula node must be an allowlisted prefix list")
        op = node[0]
        if op == "const" and len(node) == 2:
            return (op, _number(node[1]))
        if op == "var" and len(node) == 2:
            name = node[1]
            if type(name) is not str or name not in VARIABLES:
                raise ValueError("unknown formula variable")
            variables.add(name)
            return (op, name)
        if op == "neg" and len(node) == 2:
            operators[op] = operators.get(op, 0) + 1
            return (op, visit(node[1], depth + 1))
        if op in ("add", "sub", "mul", "div") and len(node) == 3:
            operators[op] = operators.get(op, 0) + 1
            return (op, visit(node[1], depth + 1), visit(node[2], depth + 1))
        raise ValueError("unknown formula operator or arity")

    normalized = visit(expression, 1)
    return normalized, variables, {"nodes": nodes, "depth": depth_seen,
                                   "operator_counts": operators,
                                   "distinct_variables": len(variables)}


def _evaluate(node, bindings):
    op = node[0]
    if op == "const":
        return node[1]
    if op == "var":
        return bindings[node[1]]
    first = _evaluate(node[1], bindings)
    if op == "neg":
        return _number(-first)
    second = _evaluate(node[2], bindings)
    if op == "add":
        result = first + second
    elif op == "sub":
        result = first - second
    elif op == "mul":
        result = first * second
    elif op == "div":
        if second == 0.0:
            raise ValueError("division by zero")
        result = first / second
    else:
        raise ValueError("unknown normalized operator")
    return _number(result)


def evaluate_expression(expression, bindings):
    """Inspect and evaluate one bounded dimensionless prefix tree over binary64."""
    normalized, required, complexity = _normalize(expression)
    if (type(bindings) is not dict or len(bindings) != len(required)
            or any(type(key) is not str or key not in required for key in bindings)):
        raise ValueError("exact referenced variable bindings required")
    safe_bindings = {key: _number(value) for key, value in bindings.items()}
    value = _evaluate(normalized, safe_bindings)
    return {"profile": PROFILE, "expression_sha256": fingerprint(
                {"profile": PROFILE, "expression": normalized}),
            "complexity": complexity, "value": value,
            "scientific_acceptance_evaluated": False, "g08": "WAIT"}
