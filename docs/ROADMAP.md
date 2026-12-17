# Master Roadmap 0.1
Delivery order uses gate dependencies, not dates. 16-week engineering plan remains illustrative; prospective testing may need months.
| Phase | Scope / output | Gate | Status |
|---|---|---|---|
| APE-00 | Charter, constitution, architecture, contracts, decision rules | G00 documents coherent, examples validate, owner scope accepted | FOUNDATION DRAFT COMPLETE |
| APE-01 | Evidence matrix, research skill library, competency plan | G01 source traceability, skills present and proficiency demonstrated | OPERATIONAL PASS (14/14; issue #2 independent scenario review) |
| APE-02 | core, dataset/experiment registry, CLI, CI | G02 tiny deterministic experiment end-to-end fingerprinted, duplicate/error tests | MERGED (PR #1; independently reviewed technical gate) |
| APE-03 | math/scoring, null distributions, generators | G03 analytic values, seeded reproducibility, invalid input rejection | MERGED (PR #3; independently reviewed technical gate) |
| APE-04 | chronological splits, purge, leakage, score/calibration, blind custody | G04 malicious future data rejected, locked test inaccessible to research role | R1 MERGED (PR #5); R2 MERGED (PR #6); R3 MERGED (PR #7); Windows synthetic rehearsal accepted ([issue #4](https://github.com/trung-via/AI-Probability-Engine/issues/4#issuecomment-7802736420)); R4 MERGED (PR #8), prospective synthetic preflight; R5 MERGED (PR #9), RFC3161 lab signature rehearsal; R6 FreeTSA synthetic pilot offline verifier and manual handoff: actual external response, trust and revocation not verified; EXTERNAL AUTHENTICATED CUSTODY NOT VERIFIED (NO PROMOTION) |
| APE-05 | synthetic and general forecasting controls | G05 negative/positive gates in ACCEPTANCE | WAIT |
| APE-06 | Mega 6/45 dataset, null research and multiple tests | G06 source audit, uniform baseline, meaningful conclusion including no edge | WAIT |
| APE-07 | Vietnam stock data, 1/5-session labels, simple challengers, cost simulation | G07 point-in-time and out-of-sample evidence; no real trades | WAIT |
| APE-08 | constrained symbolic discovery + PySR adapter | G08 planted formula recovery/generalization; null false positive control | WAIT |
| APE-09 | autonomous research/dispatch/review bounded loop | G09 3 reproducible loops, validator isolation, budget termination | WAIT |
| APE-10 | prospective forecast ledger, monitoring and reconciliation | G10 timestamp receipts and powered prospective evaluation | WAIT |
| APE-11 | Windows production, scheduler, dashboard, recovery | G11 restart/retry tests, complete traceable loop, monitoring | WAIT |
## First Engineering packet APE-02-R1
Scope: create ape/core.py (load_config; immutable IDs), ape/data.py (dataset manifest hash and validation), ape/research_memory.py (SQLite experiment registry with idempotency), ape/cli.py (register/run/report), tests for each. Do not create empty prediction or adapter modules. Reuse contracts as starting point; use only stdlib initially. Preserve foundation docs except explicit versioned corrections. Run minimal component checks then all foundation tests. Record command, test output, commit SHA, limitations. Acceptance: sample synthetic experiment metadata registered, same content yields same fingerprint, duplicate registration safe, invalid timestamp and hash rejected, end-to-end report references evidence. APE-02 must not claim validated forecasting.
