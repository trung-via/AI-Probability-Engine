# Prediction Engine V2 — P101–104 historical research API
This additive, stdlib-only path implements the owner handoff
[APE-PHASE101-120-20261227-01](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8113321156).
It is **historical-only** and changes neither historical binary v1 nor the
prospective v1 APIs, evaluator, models, scientific gates or schedules.
Current validated scope is synthetic technical fixtures, not real-data
forecast skill, point-in-time source proof, release custody or deployment.

## Run and reproduce
```console
python tools/run_prediction_v2.py catalog new-catalog.json
python tools/run_prediction_v2.py demo new-demo.json
python tools/run_prediction_v2.py verify new-demo.json
python tools/run_prediction_v2.py run registered-input.json new-report.json
python -m unittest discover -s tests -p test_prediction_v2.py -v
```
Output is canonical JSON, immutable via the existing historical write-once
helper. Identical rerun on the same source revision and input returns the same
file digest; conflicting output fails. The report also has a canonical
content digest; the file digest includes that digest field. Verify
recomputes committed score-pair/summary semantics from the included available
outcome rows, source/model lineage and hashes. Detached verify checks structural
integrity only; it lacks the full revision catalog and cannot validate fitted
labels against it. The normal run/reconciliation checks each admitted fitted
row against the supplied latest actually available revision at the fitting
cutoff. Neither path proves external authenticity or reconstructs the full
original input snapshot from a digest.

To obtain a complete inspectable JSON example of the input schema:
```python
from ape.core import canonical_json
from ape.walk_forward import synthetic_fixture
print(canonical_json(synthetic_fixture()))
```

## Input and issuance
The top-level JSON object has exactly `config`, `provenance`, `targets`,
`observations`, and `reconciled_at`. Config declares raw train/development
origin widths, expanding vs fixed rolling, step origins, a unique recent
size grid, common fit-attempt budget and candidate IDs (recent,
development_recent, binary_logistic_trend). One evaluation origin per fold,
never overlapped. Provenance declares source URL, license, timezone and
availability basis; the caller owns rights and actual availability evidence.

Each target contains a unique target ID, series ID, target definition (include
units/label rule where material), UTC-normalizable origin, target start/end,
exact origin-to-end horizon in seconds, and `spec`. All equal raw origins
remain together. Separate horizons and representation/definition groups are
not pooled. No joint temporal law is inferred from multiple horizons.

Observations are explicit target/revision IDs, actual available-at timestamps
and labels. Revisions may exist after a candidate's origin, but only the
latest strictly visible revision may enter each train/development partition.
Unknown/no observation or latest null stays unknown, not zero. Label
availability cannot precede target end. Train is purged if label_end or
availability reaches the next raw development boundary; development likewise
before test origin. Missing rows do not shift boundaries. Model fitter also
checks source times, same series/definition/horizon/shape, unique ordered
fitting IDs, and valid nonnull labels independently. No held label or future
revision catalog enters model state. A prior held label may enter a later
rolling fold **only after** actual publication before that fold's fitting
boundary; it is never reused as independent confirmation. Per-origin evidence
hashes do not contain the full future snapshot; the report snapshot hash does.

The prediction receipt explicitly binds normalized target, candidate,
actual model ID/version/digest, baseline ID, protocol, code, as-of source
digest, availability at/before origin, distribution, uncertainty semantics,
PREDICT/BASELINE/ABSTAIN and reason. It cannot advance a formal gate. Its
associated source and model body are included; rehashed inconsistent
fitting lineage, wrong fallback or future labels are rejected on
reconciliation. Rehashed alias IDs cannot duplicate a logical target (same
series, definition, horizon, representation and origin); fitted rows also
require unique logical identity and consistent IDs across receipts. The model
never asserts timestamp authenticity.

## Representations and objectives
| spec.kind | Additional shape | Distribution | Primary loss |
|---|---|---|---|
| binary | none | probability p of declared event | native Brier |
| multiclass | ordered unique classes | normalized probabilities | native summed multiclass Brier |
| count | max_count (registered finite domain 0..K) | normalized finite PMF | natural negative log mass |
| quantile | strictly increasing levels in (0,1) | noncrossing quantiles | native equally weighted mean pinball |
| joint_empirical | ordered unique components | <=128 complete vectors, equal draw weight; preserves within-vector dependence | native empirical Energy Score beta=1 |
| marginal_quantiles | ordered components + levels | one quantile row/component, **no joint law** | mean native marginal pinball |

A count outside the **declared bounded target domain** is rejected: no
silent cap, truncation, artificial zero or overflow scoring. Declare a
suitable domain prospectively; unbounded count laws remain unimplemented.
Count NLL uses the committed positive mass at the exact count; zero
observed mass is an explicit unavailable finite score, not a disguised
clipped score. V2 empirical count forecasts use add-one smoothing.
Quantiles use exact-rational convex interpolation and round once. Joint
vectors require comparable declared units/scales; no silent rescaling.
The uncertainty field describes the distribution only: no parameter CI,
coverage guarantee, cross-horizon independence or joint marginal claim.

## Scoped candidate catalog (not a new registry service)
P91 [original inventory](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8111757529)
was read back in full from its exact private archive SHA
58111934cd1aebfbe75d8b10a9f8d64b50688cd7f22441d2df94611a01ac8cdf.
Its 17 native primitive entries are linked in this static catalog, but
primitives and documentation are not runnable model candidates. Existing
historical v1 is separately runnable. PySR, HGB, Chronos, ETS, NB2 and
competing hazard remain research references; no provider or installation.

V2 models: empirical baseline (Beta/add-one PMF, type-7 quantile or recent
bounded empirical joint draws); recent fixed suffix (size declared);
development-selected recent suffix (same development rows across grid, no
development refit); native binary logistic time trend (train-only;
unsupported types or failed fit fall back). Actual attempts, budget refusal,
fit error, no development labels and no information are recorded. The
registered target kind/series/horizon/definition is identical across all
candidate and baseline arms. No arbitrary external feature or model loading;
P92 historical feature workflow remains separate. The new V2 command does
not replace it. V2 is a bounded comparison consumer, not an autonomous
selection/deployment service.

Each issued target must contain the full declared candidate roster and
one baseline, even if some arms abstain, fall back or the outcome is unknown.
The pair table contains one row for each declared candidate and issued target,
with scores only for matched known outcomes with finite scores; explicit
unavailable score, abstention, fallback and unknown counts. The reporting
groups are representation, target definition, series, horizon and metric;
same-cohort candidate means and adverse counts use the intersection where
all candidates and baseline have a matched finite score. Own-paired means
are diagnostic only; no ranking on unequal coverage, no cross-kind loss
aggregation or independent-row CI claim. No automatic model default.
