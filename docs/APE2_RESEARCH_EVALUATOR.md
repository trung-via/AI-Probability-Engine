# APE 2.0 experimental binary evaluator (W08, offline only)

This additive interface does not train models, fetch data, issue forecasts,
select a threshold, change the frozen scorer, or use a hidden holdout. A hash
pin authenticates bytes relative to the caller's independent retained pin,
not when the model or label was actually observed.

## Stage 1: rolling benchmark and immutable-by-content forecast manifest

`ape.ape2_benchmark.rolling_origin_windows(metadata, cutoffs, ...)` returns
train/test IDs for one declared horizon. Metadata is strictly chronological;
unknown maturity cannot be admitted to training. Every listed held source
group is excluded from training at every cutoff, including past samples from
that group. Training label availability must be strictly before the cutoff;
equal timestamps are conservatively excluded. This helper does not fit any
model. The caller freezes model selection on a separate earlier dev fold.

`freeze_predictions(task, rows, frozen_at=...)` accepts a single task
definition, seconds horizon, held split interval, source groups, known-ahead
feature names, locked arms including strongest C and optional equal arm,
first-observed label policy, epsilon, block size, replicates, and seed. Row
identities and logical event tuples are unique. Row-level features carry
event/availability timestamps and source hashes. A feature valid in the future
is admitted only if its name is explicitly declared known-ahead and its
available timestamp strictly precedes cutoff. Ordinary observations require
both event and availability strictly before cutoff, and availability cannot
precede their event. Equality is permitted only for declared known-ahead
synthetic fixture availability (where simulated calendar ordering is known);
this preserves the original p-only fixture manifest, not public PIT evidence.
Unknown-order RFC3339 -00:00 and malformed UTC offsets are rejected using the
shared version-store timestamp parser. Status VERIFIED/PROXY/UNKNOWN
is caller-declared metadata, never an independent provenance verdict.
Synthetic fixtures must be explicitly distinguished from public historical.

Before labels are released, persist the full canonical manifest and its
`prediction_sha256` independently (exact authorized existing storage).
`evaluate_frozen(manifest, expected_prediction_sha256, labels, released_at=...)`
rebuilds the manifest and rejects tampering even if the caller-supplied
manifest itself was resealed, provided the retained external expected pin
remains unchanged. Labels are binary first-observed only, with availability
at or after target end and strictly before release; unknown labels use null y,
available_at and version_sha. Duplicate/unknown label IDs reject. A
revised-label sensitivity analysis requires separate evidence, not replacing
or adding a second independent sample. The evaluator cannot establish the
truth of caller-provided first-observed versions/timestamps from a digest.
Historical source labels may have existed before the offline research freeze;
that is retrospective evidence only. A formal blinded release must continue
to use the existing independent custodian and approved evaluator.

The primary comparison uses identical complete-case rows for all declared
arms, reporting requested, known labels, unknown labels, arm coverage and
abstentions. Remaining rows are not silently removed. Positive and negative
Brier losses are separate. Brier and NLL paired intervals use the frozen
scorer's existing circular time-block bootstrap with synchronized UTC-origin
date groups (not IID rows). Observed date positions, missing calendar gaps,
and per-source subgroups remain visible. Block length/seed are fixed from
dev/preregistration, not altered to rescue sparse held sets. If fewer than
twice the fixed block length of dates, the interval is null. Intervals are
descriptive, not an independent confidence or scientific PASS claim.

## Stage 2: score diagnosis (never a recalibration of held predictions)

`ape.ape2_diagnostics.corp_brier` groups ties and uses adjacent integer
pool comparisons to form a sample-level monotone fit. Raw Brier equals
MCB - DSC + UNC, where the monotone-fit loss defines MCB and DSC. The result
only exposes aggregate reliability plateaus, not calibrated test p values
or a fitted predictor. Finite-sample empirical discrimination and
miscalibration are diagnostics, not unbiased population estimators.

`triptych` adds AUC with half credit for equal scores, a declared threshold
grid with observed ROC rates and Murphy elementary score, and the exact
piecewise-linear integral (equals Brier). The curve does not optimize a
threshold. A prechosen fixed threshold or separate `NO_ALERT` policy can
be scored with actual TP/FN/FP/TN and FP / actual negative count. No-alert
does not abuse a threshold >1, and differs from threshold=1 if any p=1.
Absent positive/negative strata yield null rates.

## Foundation-first audit

- FEV https://github.com/autogluon/fev/tree/31b2c14a24403f2a8b7a892ae4158e70b2a88d07
  Apache-2.0; `src/fev/task.py` Window and Task cutoff, horizon and rolling
  evaluation; `metrics.py`. Adopt cutoff/horizon/task structure, not
  benchmark dataset/weights. No package installation or upstream execution.
- GIFT-Eval https://github.com/SalesforceAIResearch/gift-eval/tree/2fcf6d02aa33647dd23b4388c7698d1e3bf9aba8
  Apache-2.0 code; `src/gift_eval/data.py` Dataset train/validation/test_data
  offsets and generated rolling instances. Adopt time split, not source
  licenses or data eligibility; public benchmark exposure is uncertain.
- model-diagnostics https://github.com/lorentzenchr/model-diagnostics/tree/c561b5ccafe2709538bbfaf6a6c4b21b8fd63400
  MIT; `src/model_diagnostics/scoring/_scoring.py` decompose; isotonic
  utility. Adopt score decomposition principle with independent stdlib
  implementation. Not installed or executed.
- reliabilitydiag https://github.com/aijordan/reliabilitydiag/tree/a3d35725a5e419e09b2923643d80970655340af5
  DESCRIPTION explicitly GPL-3; R `reliabilitydiag.R`, not ported or copied.
  Conceptual CORP only (also tested historically in APE FF48).
- Dimitriadis, Gneiting, Jordan, Vogel, [Triptych v1](https://arxiv.org/abs/2301.10803v1)
  (25 Jan 2023), independent mathematical implementation of complementary
  reliability, ROC, Murphy and decomposition principles.

No dependency or model weights downloaded. Windows/Python stdlib tests
are local, no external model benchmark. Existing `ape.mathematics`
binary scores and grouped bootstrap are reused untouched.
