# Public retrospective binary cohort summaries

`ape.research_memory.summarize_public_binary_cohorts(series, cohorts)` checks
aggregate evidence and returns a content-addressed summary. It does not add
to the SQLite Registry, fit or calibrate a model, trigger a decision, assert
data rights, or verify when evidence was created. Retain exact versioned
reports and their evidence references in the existing project record
([Issue #13](https://github.com/trung-via/AI-Probability-Engine/issues/13)).
A digest binds content, not provenance, custody, or time.

The series supplies SHA-256 identities for the frozen model, target,
ordered predictors, primary and constant comparators, and uncertainty
convention, plus the shared Brier convention and binary natural log-loss
clipping (Brier is built in; `epsilon` is supplied). Cohorts reference the
canonical series digest, the exact source artifact digest and a separate
evaluation evidence digest. Supply inclusive requested and actually
scored first/last ISO dates, a `COMPLETE_DECLARED` or `PARTIAL` coverage
declaration, observation/event counts, paired adverse counts, and Brier
and log loss for the model and both comparators. Calendar completeness is
caller-declared and not inferred from the first and last scored dates.
Use separate cohorts whose requested and scored date extents are disjoint
and ascending. Missing/reversed intervals and mixed metadata are rejected.

Collect the primary Brier-skill and log-loss-difference intervals in
`primary_intervals` (`null` if unavailable). The helper validates and
retains intervals as supplied, without re-estimating uncertainty;
the constant comparator is point-descriptive only. Brier skill is
`1 - model / comparator`, and is `null` when comparator loss is zero.
Log-loss difference is model minus comparator. Outcome date coverage,
aggregate inputs and both comparator points remain explicit. The
function validates consistency of the supplied structure, not independent
provenance, outcome correctness, or statistical validity.

## Why preserve both comparators and coverage

The real Treasury public retrospective audits used a frozen model.
Against the lag-only primary comparator, relative Brier improvement
was 33.64% in 2024 (53 dates assessed, 8 rises), 16.66% in 2025
(52 assessed, 14 rises), and 2.21% in available 2026 data
(41 assessed, 20 rises). The 2026 source request went through November
30 but scored only through October 13, so it is `PARTIAL` and its
primary interval included deterioration. The constant comparator
beat the candidate in that partial cohort. The original 2024
summary lacked exact scored extent dates, so it remains separate
historical context and is not imported as a validated cohort.
The regression uses exact sanitized 2025/26 aggregate values only,
not rows or package downloads. An issue-date proxy is not verified
as-published availability. No scientific or release decision follows.
