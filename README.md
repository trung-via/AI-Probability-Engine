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
```

`demo_pipeline.py` links causal local/shared-macro features, audit lineage, purged chronological train/calibration/test folds, fitted logistic and Platt/isotonic models, proper scores (including empirical CRPS and multivariate Energy Score), native pre-target manifest/reconciliation and verified receipt dashboard. It uses only synthetic inputs, one pre-issue origin for six held targets, explicitly one missing observed label, and temporary files; it prints one canonical JSON receipt. Binary and continuous forecasts are separate illustrative laws. The dashboard counts two receipts on overlapping targets, not independent evidence. Later synthetic calibration uses the complete designated test fold without altering the earlier UNKNOWN reconciliation. Neither deterministic replay nor CI establishes live forecasting skill, timestamp evidence, independent custody or scientific gate passage. G04 remains conditional; G05–G11 WAIT, and no prospective commitment/schedule is changed.
