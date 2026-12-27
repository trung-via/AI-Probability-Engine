# Operational Dashboard v3 — Supervisor V2 readback extension
P206–209, APE-PHASE181-210-20261227-01. Existing read_dashboard/render_html APIs and old receipts unchanged. No new database, worker, queue, registry, service or scheduler.

## Source observations
- read_supervisor_v2_projection accepts only an independently pinned *quiescent snapshot* descriptor: path, sha256 (raw SQLite bytes), checkpoint_sha256 (existing supervisor checkpoint), code_sha256 (the runtime that produced the ledger), observed_at (UTC readback, not audited event time).
- Snapshot must be regular, bounded, have no WAL/SHM/journal. The immutable SQLite read-only URI with PRAGMA query_only verifies one transactional state using the supervisor V2 _state and _checkpoint. Source byte hash checked before/after. Not appropriate for active mutable DBs. Reject unknown code, wrong pins, future time, checksum/event/receipt/catalog mismatch.
- code_fingerprint covers all flat modules/contracts. A historical ledger produced by a pre-dashboard commit must be read from the retained exact source checkout (no patching fingerprint). If this runtime is gone, do NOT weaken verification or infer metrics. A local offline importlib overlay of the new dashboard file, with the unchanged old ape package and old code fingerprint independently verified, is one way to use the retained source. Normal integrated runtime handles ledgers created after its own exact version.
- Source raw digests, byte counts, semantic payload and registry pins displayed; no paths, source URL/notes, labels, private raw data, model parameters, lease ID, or unconstrained strings.
- Pipeline statuses/receipt IDs and parent job receipt IDs, recorded run/model issued counts, fallback groups, paired/adverse counts derive only after exact verifier. G2 development selection shown separately from G3 outcome/MEMORY. No model or gate promotion.
- Applied handler fit attempts, elapsed and CPU aggregate from completed receipts (including repeated model fits as reported by native V3). Reserved jobs/fits/seconds vs measured values separate. Not wall-clock batch duration, hard process constraints, inferred speed, number of active worker processes or RAM. Single active ledger slot at most; actual CPU worker pool, queued wait time, RAM, retry and prevented duplicate counts UNKNOWN unless separately measured in a retained official receipt. Control event counters derive from verified ledger.
- Absence of V2 snapshot => UNKNOWN, not zero. Freshness is elapsed since retained readback, not result's scientific age.
- read_dashboard_v2 composes original read_dashboard with same V2 projection. Vietnamese summary cards show completed jobs / job budget, completed fits / reserved fits, measured handler elapsed and active ledger slots; an explicit missing or stale state is not a zero or live count. Technical receipt tables and IDs remain below. render_dashboard_v2 recomputes from pinned sources and requires expected projection digest; no arbitrary resealed JSON render path. Existing original dashboard renderer used, all added text escaped. Actual owner output is a local HTML file produced separately (write-once output), not a live service.

## Example
```python
from ape.operational_dashboard_v3 import read_dashboard_v2, render_dashboard_v2
# snapshot file and pins come from the exact authorized V2 receipt (not discovered from a mutable ledger).
entry = {"path": "snapshot.sqlite", "sha256": "<file SHA256>", "checkpoint_sha256": "<verified checkpoint>",
         "code_sha256": "<exact runtime code SHA256>", "observed_at": "2026-12-27T10:00:00Z"}
read = read_dashboard_v2({}, entry, as_of="2026-12-27T11:00:00Z")
html = render_dashboard_v2({}, entry, as_of="2026-12-27T11:00:00Z", expected_sha256=read["dashboard_sha256"])
with open("dashboard-v2.html", "x", encoding="utf-8") as f:
    f.write(html)
```
Actual snapshot/expected pins must be externally retained; the sample placeholders are not valid digests. Existing v3 entries may contain prior source/queue/formula/shadow pinned receipts. This extension does not re-label any prior data as V2 evidence.

## Verification
New tests/test_operational_dashboard_v3_supervisor_v2.py uses clearly declared synthetic fixtures and the existing supervisor/real V2/V3 model code, never actual public source access. Cases verify no observer-side refit or RW connector; byte-identical readback; stale/future/pin mismatch; WAL refusal; ready/pause/resume; budget exhaustion and interrupted UNKNOWN no replay; unknown absence; exact synthetic shadow / idempotent duplicate / conflict. Existing supervisor tests cover transfer identity/dependencies and lease admission. A genuine historical public run's ledger is separately rendered only under exact retained code and real readback pins. Heartbeat is not an implemented independent process measurement; lease status is observed from recorded evidence. Synthetic fixture tests are not actual operational service uptime. No USGS/hidden outcome, live forecast, source/provider transaction, or schedule changes.
