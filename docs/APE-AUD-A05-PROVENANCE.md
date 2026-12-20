# A05 — dataset provenance acceptance boundary

This is a synthetic audit, not approval to obtain data or advance G04/G05.

| Existing check | Establishes | Does not establish |
|---|---|---|
| Dataset JSONL verifier | Uploaded bytes agree with caller-supplied SHA-256 and row count; parseable values; publication at or before cutoff; duplicate key rejected | Source independently controlled the bytes; same value existed then; licensing, ingest time, expected universe/coverage |
| As-of feature audit | Selected metadata is an exact, latest eligible record among supplied rows; future and ambiguous records excluded | Catalog or selected-feature completeness; fact accuracy; availability assertion independently verified; feature values |
| Chronological split | Same normalized origin stays in its fold; label available at next fold's first origin is purged | Point-in-time universe, original collection evidence, independent data custody |

Before a real dataset is even considered, freeze a reviewed versioned manifest that records:

- Original authorized source/collection method, access terms snapshot and independently attributable rights decision, source feed/version and record IDs; do not treat the existing `VERIFIED` enum as evidence by itself.
- Exact immutable raw artifacts and hashes, registry/fetch receipts, source timezone and units, event/publication/ingestion timestamps with revision/adjustment origin and interval, and the transformation code/config and output digest.
- Declared expected universe/calendar/coverage and known omissions; reconcile counts, duplicates, gaps and source anomalies against an independently attributable listing. Confirm that delayed releases or later revisions cannot alter earlier as-of views; never retrofit an availability time based on ingestion alone.
- Exact split boundaries, label availability and purge, required features and train-only fit. Keep raw private data and held-out outcomes outside public repository/CI. Unresolved rights, incompleteness, disputed fields, or missing point-in-time evidence means HOLD, not a scientific pass.

Synthetic tests document current behavior. This document introduces no ingestion adapter, runtime predicate, new grant or verified real-data claim.
