# APE-08 public numeric arithmetic discovery

Run `python -m tools.g08_arithmetic_search`. This is actual bounded
enumeration and coefficient fitting, separate from the fixed G05 XOR and
clock-rule catalog. Numeric squared error only: no probabilities, market
or wagering data, external dependencies, or claimed forecasting skill.

## Frozen public engineering protocol

Each control uses 64 research rows and 32 separately seeded held rows
(seeds 20261224 and 20261225). x0 and x1 are independently uniform on [-2,2].
The positive label is 1 + 1.75*x0*x1; the negative label is independent
uniform noise on [-2,2]. This is one illustrative frozen split per control,
not a null-rate estimate, power analysis, or independent confirmation.

Each fit first scores the train-target mean. The fixed enumeration order
is x0, x1, x0*x0, x0*x1, x1*x1, x0+x1, x0-x1, x1-x0, x0/x1 and x1/x0.
Fit intercept and slope to each basis by least squares using research only.
This is 11 attempts including baseline, capped at 30. Constant research
labels stop after baseline. Reject undefined domain or degenerate features;
record all attempts, scores, exact duplicates (same canonical expression
fingerprint, not algebraic equivalence) and reasons. The fitted expression
contains the actual coefficients and feature AST. Its evaluator enforces the
existing bounded arithmetic profile.

Minimize research MSE divided by baseline research MSE plus 0.01 per
additional AST node over baseline; deterministic catalog order resolves
ties. A challenger is selected only when score is at most 0.90. Freeze
baseline/selected identities before any held scoring. Score only that
challenger and the same mean baseline on the held rows once; never refit
or fall back if its domain fails or loss is worse. This is an in-process
workflow, not authoritative one-time custodian enforcement. Reports
include both unadjusted held MSEs (where defined), the evidence type,
candidate identity and counts. Only the CLI-generated controls carry the public generator case, fixed
seeds and nominal partition sizes. The generic function takes caller
rows, reports actual lengths and algorithm configuration only, and never
claims generated or verified provenance. Public controls can be examined
by anyone and must not be reused for blind confirmation.

G08 remains WAIT. Do not infer false discovery rate from one negative
case, general symbolic recovery from one exact interaction, or predictive
utility from either result. Independent confirmation needs a separately
frozen domain, actual custody, alternatives, uncertainty and trial budget.
