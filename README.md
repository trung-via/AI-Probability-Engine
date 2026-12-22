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
The CLI `python -m ape.cli --db PATH register --spec SPEC --manifest MANIFEST --data JSONL` verifies the actual dataset bytes, registers a content fingerprint and refuses conflicting reuse of a research ID. Use `run RESEARCH_ID` and `report RESEARCH_ID` to produce/retrieve the deterministic metadata receipt. Receipts do not prove forecasting skill or prospective timestamp custody. R1 supports a narrow synthetic UTF-8 JSONL observation contract (maximum 2 MiB, rejected before decoding; LF and CRLF accepted). Live data and model runs are deferred.
