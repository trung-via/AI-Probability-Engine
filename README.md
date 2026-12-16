# AI Probability Engine (APE)
Baseline 0.1.0 — APE-00/01, 2026-12-16. Owner: Trung. Research coordinator: Mark.
Status: foundation documented; engine and live performance NOT implemented or verified.

APE is a local-first, evidence-driven research system for mathematical discovery and probabilistic forecasts. Start with synthetic controls, then experimental lottery randomness and Vietnam market forecasting. No automated gambling or real-money trading.

## Start
Python 3.12+ standard library only for foundation checks:
```sh
python -m unittest discover -s tests -v
python tools/check_foundation.py
```
These verify document/contract consistency and sample invariants, not forecasting skill.
Read docs/CHARTER.md, CONSTITUTION.md, ARCHITECTURE.md, RESEARCH_EVIDENCE.md, ACCEPTANCE.md, ROADMAP.md, OPERATIONS.md. Load skills/research-router/SKILL.md for any APE task. Draft skills are project-local; they are not installed ChatGPT skills.

## Core R1 (0.2.0)
Run a self-contained synthetic metadata workflow: `python tools/demo_core.py`.
The CLI `python -m ape.cli --db PATH register --spec SPEC --manifest MANIFEST --data JSONL` verifies the actual dataset bytes, registers a content fingerprint and refuses conflicting reuse of a research ID. Use `run RESEARCH_ID` and `report RESEARCH_ID` to produce/retrieve the deterministic metadata receipt. Receipts do not prove forecasting skill or prospective timestamp custody. R1 supports a narrow synthetic JSONL observation contract; live data and model runs are deferred.
