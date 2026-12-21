# APE-08 exploratory bounded formula contract

Use `ape.bounded_formula.evaluate_expression(expression, bindings)` on
already-decoded inert Python lists and a plain binding dictionary. This API
does not parse text, files, or JSON itself and never runs user-provided code.
A future transport would need its own size/depth limits before decoding.
No PySR or Julia dependency, search, coefficient fitting, or scoring is added.

Allowed prefix lists: `["const", number]`, `["var", "x0"]` (names x0–x7),
`["neg", a]`, or two-argument `add`, `sub`, `mul`, `div`.
Arity is exact; bindings must be plain, string-keyed and present exactly for
the referenced variables. This profile is dimensionless; it is not a unit
checker. Count every syntactic node occurrence, including leaves, with
root depth 1, maximum depth 8 and maximum nodes 63. Report nodes, maximum
depth, operator counts and number of distinct variables.

Numbers accept built-in int/float only, not booleans, and are normalized
to Python binary64 float (integer conversion can round). Canonicalize
negative zero to positive zero. Leaves and each intermediate result must
be finite with absolute value at most 1e100; no clamping or NaN sentinel.
Division by exact zero raises an error, including zero after underflow.
Ordinary binary64 rounding and underflow are allowed. Evaluation follows
the expression's original grouping and order; use this profile only inside
a separately tested numerical domain.

The SHA-256 is APE's canonical JSON fingerprint of the profile plus
normalized syntax, not bindings, results, or an algebraic equivalence
class. Numeric spellings that normalize identically hash the same;
operands are not sorted and expressions are not simplified. Algebraically
equal expressions may have different hashes and floating-point outcomes.

No candidate search, null/plant recovery, independent validation or
deployment evidence. A future search must freeze domains, baselines,
complexity penalties, trial limits, seeds and independent evaluation.
This API does not advance G08; formal G08 remains WAIT.
