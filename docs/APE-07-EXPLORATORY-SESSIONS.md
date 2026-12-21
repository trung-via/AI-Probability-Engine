# APE-07 exploratory calendar-indexed endpoint metadata

`ape.market_sessions.map_target(manifest, calendar, observations,
origin_session=..., prediction_cutoff=..., horizon=...)` is a pure
local validator/mapper returning a status dictionary and a G04 `Sample`
(or `None`). It takes no actual close value, label, return, or data file.
Synthetic fixtures are invented. No source is contacted or authorized.

The fixed manifest version is `APE.HOSESessionMap.v1`, entity
`HOSE:VN_INDEX_PRICE_INDEX`, timezone `Asia/Ho_Chi_Minh`, and rights scope
`LOCAL_EXPLORATORY_ANALYSIS_ONLY`. Provide calendar version, calendar and
rights evidence references, plus canonical SHA-256 fingerprints of the
calendar and observations using `ape.core.fingerprint`. The complete
declared interval is the supplied calendar list; digest verifies exact
bytes after canonical serialization, not that the exchange schedule is
complete or that the evidence reference is genuine. Rights and provenance
must be approved independently before supplying real metadata.

The calendar requires one ascending unique row per venue trading session,
with `session` local ISO date and actual `close_at` in UTC Z. The profile
only supports modern Vietnamese UTC+07 sessions from 2000 onwards. An
official confirmed holiday is omitted from the calendar; a missing close
publication is never omitted from that calendar to compress horizons.
Each original-close observation supplies `session`, `available_at` (UTC Z
or null when unknown), and an opaque `source_ref`. Duplicate originals and
publication before close fail closed. Never infer publication from the
schedule or ingest time. Revisions are not accepted by this original
publication profile; use reviewed as-of revision handling upstream.

Map only exact +1 or +5 calendar sessions. Origin availability must be at or
before its prediction cutoff on the same local day. Missing origin or exact
target publication emits an ineligible status without shifting target. A
known target endpoint retains its actual close and separate label availability
timestamp. Missing intermediate publications are counted without changing
the endpoint; windows needing those rows must handle that gap explicitly.
Use the returned Sample in the existing chronological split and purge.
No corporate-action, security price, total-return identity, trade simulation
or forecasting calculation is supported. G07 stays WAIT.
