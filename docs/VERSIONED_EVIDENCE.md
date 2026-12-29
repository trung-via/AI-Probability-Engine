# APE 2.0 exploratory version evidence (P1221–1260)

This additive stdlib module `ape.versioned_evidence` is an offline in-memory
reference adapter, not a production store, external source verifier, or
prospective forecast ledger. No existing consumer/default or frozen scorer is
changed. Exact source artifacts, permission and temporal claims remain external
evidence obligations.

## Contract

- Construct a frozen `VersionRecord` with explicit source, series, site,
  event/valid UTC times, optional issue/publication/first-observation times,
  revision ID and explicit previous revision ID, source SHA-256, evidence
  reference, availability status, unit, kind, finite numeric value or null;
  labels require an explicit maturity time.
- All time inputs must be full timezone-aware ISO timestamps. Normalize to UTC
  before key construction or comparison. Fraction precision beyond six digits,
  ambiguous unknown offset `-00:00`, invalid dates, naive dates, and timestamp
  inconsistencies are refused. Event/valid time may be in the future for a
  forecast already issued, never for an actual or a learning label.
- Key = (source, series, site, event_time, valid_time). Revision identity is
  unique inside that key, and fingerprint binds all record fields including the
  source artifact digest; identical replay is a no-op, conflicting replay is
  refused. Revisions extend a same-key linear chain, no branches or overwrite.
  Different versions of a source with different reporting semantics/units need
  distinct series identities. Append requires lineage order but permits old
  revisions being downloaded later than their successors.
- `AS_PUBLISHED`: select last eligible revision only if publication status is
  VERIFIED with a source evidence reference and publication strictly before
  cutoff. VERIFIED is the caller's evidence-backed value/availability
  assertion, not an authentication effect of this module. A clock tied only to
  current document metadata, embargo or planned release without historical
  value/version binding must be PROXY/UNKNOWN in strict PIT research.
- `AS_OBSERVED`: select based on actual receipt observation time strictly
  before cutoff (not an estimated download date); source publication may be
  UNKNOWN/PROXY. A retained receipt and source digest are required evidence from
  the caller. Earliest observed time must not be backdated to historical release.
- `LATEST_REVISED`: returns chain tail for explicit sensitivity analysis only,
  always `eligible_for_as_of=False`. It is not eligible to feed any forecast.
- Equality to cutoff is excluded (ordering at equal clock is unknown); an
  unissued forecast or actual/label at the cutoff is excluded. A label must
  mature strictly before cutoff and meets availability separately.
- No version known at cutoff returns the same `NO_ELIGIBLE_VERSION` result,
  whether the key is absent or only future/unverified versions exist. This is
  important: exposing later revision IDs as a diagnostic would leak future
  existence and break prefix invariance. `history(key)` is explicitly an
  all-version retrospective/audit view, not an as-of feature API.
- The returned record is complete evidence lineage; model code must only
  project the eligible value with its admissible time basis, not use the
  retrospective metadata (e.g. a later first_seen_at) as model features.
  Explicit null is missing data, not a zero or permission to score.

Example (entirely synthetic; actual source evidence is not provided):

```python
from ape.versioned_evidence import VersionRecord, VersionStore, AS_PUBLISHED
record = VersionRecord(
    source="fixture", series="x", site="s1",
    event_time="2024-01-01T00:00:00Z", valid_time="2024-01-01T00:00:00Z",
    issued_at=None, published_at="2024-01-02T08:00:00Z",
    first_seen_at="2024-01-02T09:00:00Z",
    revision_id="v1", supersedes=None, content_hash="a"*64,
    evidence_ref="fixture-only", availability_status="VERIFIED",
    unit="count", kind="OBSERVATION", value=10,
)
store = VersionStore([record])
assert store.query(record.key, "2024-01-02T08:00:00Z", AS_PUBLISHED).record is None
assert store.query(record.key, "2024-01-02T08:00:01Z", AS_PUBLISHED).record.value == 10
```

## Foundation-first source review (read-only)

- [Feast, exact 75334f28df3e7ec4732e1909fed20d2a69ec4b1c](https://github.com/feast-dev/feast/tree/75334f28df3e7ec4732e1909fed20d2a69ec4b1c),
  Apache-2.0 code. `docs/getting-started/concepts/point-in-time-joins.md` confirms
  ordinary event-time joins can return later backfills: created-time cutoff is
  opt-in, inclusive, and expected to reflect real availability. The
  `sdk/python/feast/infra/offline_stores/offline_utils.py` query-context path
  passes `filter_by_created_timestamp` (default False). Learn the principle,
  no direct dependency or import, no claim all backends support the opt-in.
- [TimeDB, exact 5dcd12145f084dc677c9217beb3c5562e0a1162e](https://github.com/rebase-energy/timedb/tree/5dcd12145f084dc677c9217beb3c5562e0a1162e),
  Apache-2.0 code. Append-only ClickHouse `timedb/sql/ch_create_tables.sql`
  separates valid/knowledge/change time (and has configurable retention);
  `timedb/read.py` `_where`, `_read_latest`, `_read_relative_sql`
  filter knowledge time and resolve latest (knowledge_time, change_time).
  For strict APE historical correction isolation, distinguish the publication
  of each revision from the original issue timestamp; if a later correction
  keeps the earlier knowledge timestamp the inspected SQL does not separately
  constrain change time. This is source inspection, not a TimeDB runtime test.
  Learn the time axes, do not install ClickHouse/PostgreSQL or new dependencies.
  TimeDB 0.13.0 declares Python >=3.12, pandas/polars/PyArrow/NumPy,
  timedatamodel, ClickHouse client; a working external stack is not established.
- Neither project supplies APE-specific lawful source-vintage evidence or a
  predictive model/checkpoint. No weights/data license claim is made from the
  upstream code license. APE existing `features.py` event and available-at
  lineage and `historical_evidence.py` aggregate presentation remain intact;
  this opt-in reference specifically fills explicit revision-query semantics.

Focused tests: `python -m unittest tests.test_versioned_evidence -v`.
The tests assert duplicate/no-replay, temporal and label maturity boundaries,
revision conflicts, ambiguous date/DST offsets, forecast future-valid handling,
and full result (positive and negative) prefix invariance rather than only
numeric equality. Technical readiness, not evidence of forecast accuracy.
