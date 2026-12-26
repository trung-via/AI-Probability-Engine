# AI Probability Engine (APE)
Owner: Trung. Research coordinator: Mark D.
Status: the R1 Foundation and its research utilities operate on local evidence. G04 external custody remains conditional; public retrospective and synthetic evidence does not establish live forecasting performance. See [the roadmap](docs/ROADMAP.md) and [coordination issue #13](https://github.com/trung-via/AI-Probability-Engine/issues/13) for current status.

APE is a local-first, evidence-driven research system for mathematical discovery and probabilistic forecasts. Start with synthetic controls, then experimental lottery randomness and Vietnam market forecasting. No automated gambling or real-money trading.

## Start
Run from the source checkout with Python 3.12+. Foundation checks use only the standard library. `pyproject.toml` records the interpreter and dependency requirements, not a supported wheel install; R1 reads schemas from the checkout.
```sh
python -m unittest discover -s tests -v
python tools/check_foundation.py
```
These verify document/contract consistency and sample invariants, not forecasting skill.
Read docs/CHARTER.md, CONSTITUTION.md, ARCHITECTURE.md, RESEARCH_EVIDENCE.md, ACCEPTANCE.md, ROADMAP.md, OPERATIONS.md. Load skills/research-router/SKILL.md for any APE task. Draft skills are project-local; they are not installed ChatGPT skills.

## Core R1 (0.2.0)
Run a self-contained synthetic metadata workflow: `python tools/demo_core.py`.
The CLI `python -m ape.cli --db PATH register --spec SPEC --manifest MANIFEST --data JSONL` verifies the actual dataset bytes, registers a content fingerprint and refuses conflicting reuse of a research ID. Use `run RESEARCH_ID` and `report RESEARCH_ID` to produce/retrieve the deterministic metadata receipt. Receipts do not prove forecasting skill or prospective timestamp custody. R1 supports a narrow synthetic UTF-8 JSONL observation contract (maximum 2 MiB, rejected before decoding; LF and CRLF accepted). This metadata entry point does not fetch live data or fit a forecasting model.

## Implemented foundation module map

| Architecture | Current stdlib foundation |
|---|---|
| M00 context / M01 provenance | `ape.core`, `ape.data`, `ape.cli`: strict contracts, dataset-byte commitments, local synthetic registration |
| M02 mathematics / M03 randomness | `ape.mathematics`, `ape.randomness`, `ape.mega645_bundle`: proper losses, paired uncertainty, finite-population nulls and source-audit contracts |
| M04 features / M05 discovery | `ape.features`, `ape.bounded_formula`: causal revisions/lineage and bounded expression search |
| M06 models / M07 simulation | `ape.logistic`, `ape.simulation`, `ape.market_sessions`: bounded binary fitter, controls and session metadata |
| M08 probability / M09 validation | `ape.calibration`, `ape.validation`, `ape.custody`: calibration, purged splits, synthetic custody contracts; real independent custody not verified |
| M10 prediction / M11 reality | `ape.prospective`: immutable local forecast and exact matched/UNKNOWN reconciliation contracts, not independently authenticated prospective time evidence |
| M12 memory / M13 bounded learning | `ape.research_memory`, `tools/f06_bounded_loop.py`: verified receipts, registry and three-round synthetic loop |
| M14 reporting | `ape.dashboard`: verified aggregate receipt/snapshot counts and read-only Markdown |

Run the deterministic examples from the checkout:

```sh
python tools/demo_core.py
python tools/demo_pipeline.py
python tools/f06_bounded_loop.py
python -m ape.dashboard --help
# Optional typed evidence reference index (separate lane, no scores or Registry):
# python -m ape.dashboard --typed-evidence REFERENCE.json [REFERENCE.json ...]
```

`demo_pipeline.py` links causal local/shared-macro features, audit lineage, purged chronological train/calibration/test folds, fitted logistic and Platt/isotonic models, proper scores (including empirical CRPS and multivariate Energy Score), native pre-target manifest/reconciliation and verified receipt dashboard. It uses only synthetic inputs, one pre-issue origin for six held targets, explicitly one missing observed label, and temporary files; it prints one canonical JSON receipt. Binary and continuous forecasts are separate illustrative laws. The dashboard counts two receipts on overlapping targets, not independent evidence. Later synthetic calibration uses the complete designated test fold without altering the earlier UNKNOWN reconciliation. Neither deterministic replay nor CI establishes live forecasting skill, timestamp evidence, independent custody or scientific gate passage.

The optional M12/M14 typed evidence reference lane addresses the [Phase36 six-attempt coverage gap](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8093360207). `seal_typed_evidence` and `verify_typed_evidence` in `ape.research_memory` bind one declared attempt per reference: family (binary, quantile, count, ordinal or synthetic survival-horizon), exact metric ID, evaluation unit and grouped denominators, ordered comparator pairs, and optional interval method/member digest/key. `ape.dashboard --typed-evidence` accepts one reference object per bounded local JSON file, sorts attempts and renders these declarations plus protocol, archive and evidence member SHA-256s. In the evaluated case `status=EVALUATED_REFERENCE`, the evidence member is the original result artifact and numeric losses remain there. In the pre-data case `status=PRE_DATA_NO_SCORE`, it is the original failure receipt; evaluation unit/counts are null, comparisons empty, and a failure reason required. No model/data hash is invented. The attempt counts refer only to distinct supplied references, not independent worlds, rows or hypotheses. This lane rejects inconsistent family/metric/unit declarations and repeated attempts or evidence members, but a coherent forged declaration is not detectable from a digest alone. It neither authenticates nor interprets actual scores, and does not change the v1 receipt/Registry APIs or `--receipts` reading path. Do not mix the two input lanes or treat the result as a scientific or prospective claim.
 The additive Phase43 profiles support nominal synthetic multiclass (`nominal_multiclass`, evaluation unit `synthetic_world`, held cases and arm evaluations), nested target-label audit (`target_label_audit`, same world unit, held cases and unique audit labels counted separately), and contemporary binary sensor decision (`binary_sensor_decision`, sensor rows, clock-hour and date groups). Worlds cannot exceed held or audit cases; arm evaluations cannot be fewer than held cases, but the separate audit and held denominator need not be ordered. A world-paired normal Brier interval applies only to the named multiclass Brier metric. Paid reject decision cost is explicitly illustrative, not a proper probability score; its selected 1-hour clock-block sensitivity cannot be attached to Brier or log loss. Only declared interval references are rendered, so alternate block lengths and other unrepresented diagnostics remain in the original terminal evidence. All older references retain their exact bytes and rendering; no pooled or independent-total claim.

The Phase49 additive profiles distinguish `binary_synthetic_world` (held binary Brier and clipped binary log loss, world/held/arm evaluation counts; optional separate gold calibration pairs, never combined with held observations) and `conditional_count_observed_N` (calendar-day count law conditioned on observed contemporaneous N, not an unconditional N forecast or point-in-time proof). World-paired normal Brier and log-loss intervals can only attach to their matching held metric. Conditional count NLL, strict-majority event Brier, central 80% raw-count and share-normalized interval scores each have separate metric IDs; `diagnostic_coverage_80`, `diagnostic_count_width_80`, signed share bias and absolute share error are diagnostics, not interchangeable proper losses. Calendar-block intervals are allowed only on the conditional NLL and interval-score metrics supported by the original evidence. Source importance-weighted proxy risk, effective sample size and clipping/support diagnostics remain in the original source reference, not renamed as held scores. Old reference bytes, version and CLI results remain unchanged; no new validation claim or registry.

Phase56 adds explicit joint count law profiles: `joint_count_calendar` has separate calendar-day, train-day and arm-evaluation counts; `joint_count_synthetic_world` has worlds, train/held cases and arm evaluations. Joint NLL, marginal total NLL and conditional component NLL are distinct references; component interval scores and diagnostic coverages are not joint coverage. Calendar or paired world uncertainty attaches only to the actual named score. `count_item_month` records real item series, shared months and held cells (at most one cell per item/month), with exactly the appropriate item-series-cluster or synchronized-month-block uncertainty. `count_synthetic_series` instead records independent synthetic series, regime-budget cells and held count cells; its held count NLL may have paired synthetic-series uncertainty, zero-event Brier is distinct, and oracle regret remains detached. `discrete_pit_diagnostic` is diagnostic-only: separate sampled raw/randomized/fractional TV, exact raw/randomized TV, group-vs-pooled exact randomized TV and observed/randomized-PIT lag correlation labels. The counts only describe the simulated portion, never the exact population diagnostic. No interval or proper-score reference is admitted in that profile; TV against uniformity or lag against zero is descriptive, not a scientific threshold. These labels bind declared data only, not authenticity. Numeric-control aborts that are not source failure stay in the original evidence, not invented source-no-score receipts.
 G04 remains conditional; G05–G11 WAIT, and no prospective commitment/schedule is changed.
