# True Flat Architecture
One Python package with modules delivered as needed. No microservices or distributed scheduler in MVP.
| ID | Component | Contract in → out |
|---|---|---|
| M00 | core | config/job spec → execution context, run ID |
| M01 | data | source records → versioned dataset manifest |
| M02 | mathematics | parameters → validated numeric result |
| M03 | randomness | observations/null definition → test statistic, p-value, power |
| M04 | features | as-of dataset/spec → features and lineage |
| M05 | discovery | feature data/search budget → candidate expression set, trial log |
| M06 | models | train data/config → fitted model manifest |
| M07 | simulation | generative spec/seed → synthetic dataset |
| M08 | probability | model outputs/calibration data → coherent forecast distribution |
| M09 | validation | frozen candidate/test protocol → independent evidence and disposition |
| M10 | prediction | approved model/as-of features → timestamped forecast |
| M11 | reality | actual result/forecast ledger → reconciled scores |
| M12 | memory | research evidence → searchable experiment registry |
| M13 | brain | objective/evidence → bounded research spec/decision |
| M14 | dashboard | registry/read-only metrics → report |
## Execution flow
Acquire → freeze data → register hypothesis → create chronological splits → train/search → calibrate → freeze model → independent validation → publish forecast → reconcile → research review.
Data: Parquet for immutable datasets, DuckDB for analysis, SQLite for job/evidence index. Initial standard-library bootstrap only. Store runtime artifacts outside Git; no credentials or personal banking data. Dataset revisions are content-addressed; all time values UTC with original timezone retained. Use atomic file writes, unique experiment IDs and one writer for SQLite. Failure returns structured reason; retries cannot mutate a published forecast. CPU concurrency begins at one, then benchmark; Windows target, Python 3.12/3.13 dependency compatibility pending.
Adapters are optional and isolate external packages. External dependency cannot control the validator. Proposed adapters: Qlib (stock), PySR (formula discovery; separate Julia dependency), Chronos/TimesFM (forecast models), Vnstock (data; rights and point-in-time audit pending). No downloads, third-party integration or live ingestion in this foundation.
## Data boundary
Observation: entity, event_at, available_at, ingested_at, revision_id, source, value, units. Dataset manifest: id, source, sha256, schema_version, cutoff, license_status, row count, timezone, transformations. Experiment: hypothesis, frozen data/code/config IDs, target, split, baselines, seeds, budget, acceptance protocol. Prediction: immutable ID, model/data hash, cutoff, issue_at, target_start/end, distribution; resolution separate.
