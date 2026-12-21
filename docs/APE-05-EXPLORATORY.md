# APE-05 exploratory public IID control harness

Run from the repository root: `python -m tools.g05_exploratory`. The command
takes no data or seed arguments and emits a JSON report on stdout only. It
reads no holdout, uses no network, and changes no gate or acceptance threshold.
The undersized in-process runs in unit tests are engineering fixtures only.

## Fixed v1 experiment

Run the entire search 200 times per condition (fair null, weak, strong).
The public master seed is 20261221, with separate deterministic streams keyed
by version, condition, repetition and research/evaluation partition. Every
row has four independent fair binary features. Conditional on feature 0, the
label agrees with it with probability 0.50, 0.55 or 0.75 respectively. All
rows are IID; the first 128 serve research, the next independent 128 evaluation.

Search four features in order, direct then inverse for each (eight candidates).
Each predicts 0.6 for its chosen class and 0.4 otherwise. Rank by lowest
research Brier (equivalently most agreements), with exact ties broken by first
catalog position. Evaluate the one locked selection once on the evaluation
partition. No reselection or tuning from that partition. Compare to the fair
0.5 baseline on the same rows. A discovery requires one-sided exact binomial
tail at most 0.05 and observed relative Brier reduction at least 0.01. The exact
tail is valid here because against fair IID labels the locked predictions have
independent agreement indicators with null probability 0.5. This is one
evaluation hypothesis per rerun, not eight evaluation hypotheses; no claim
is made about temporal dependence or any other candidate search.

All eight research agreement counts and the held evaluation result for every
repetition are retained in the report (including non-discoveries). It records
any discovery under the null or alternatives; planted detection only credits
selecting the correct feature and direction and discovering it. Wrong-candidate
discoveries under alternatives are separate. Each reported rate includes a
95% Wilson interval across whole reruns. Reproduce with this file's command
and capture the Git revision locally alongside the report.

## Evidence boundary

This is a public, deliberately simple, IID control of this one frozen search.
It neither constitutes formal G05 acceptance nor provides calibration,
real forecasting performance, scientific power for another protocol,
confirmatory custody or prospective evidence. Formal G05 remains WAIT pending
G04 and an independently administered, separately frozen protocol under the
unchanged [acceptance rules](ACCEPTANCE.md). Do not tune against confirmations.
