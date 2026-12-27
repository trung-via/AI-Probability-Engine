# APE operational dashboard and actual synthetic V3 shadow bridge

P178: the local command reads an explicit manifest of regular local files and
caller-pinned SHA-256 values. No discovery of hidden files, live endpoints,
background process, scheduler, or database writes. Validates V3 benchmark using shared B/F _verify_native_report against independently pinned exact report bytes, frozen payload bytes and source registry record; legacy fits and fallback are
separate. Row counts are not pooled scores; total forecasts includes empirical
baseline. Queue supports the earlier offline fixture and the bounded local
supervisor checkpoint, including UNKNOWN_EFFECT, separately labeled reserved budget and completed actual fits (elapsed handler time unknown from checkpoint)â€”not a live
scheduler. Formula section is the explicit P160â€“163 eight-group synthetic
stress receipt, externally pinned. Shadow is a synthetic comparison projection,
never a native forecast or live history. No receipt means UNKNOWN, not zero.
Observed_at means caller readback time; it is not independent source publication
or event time. More than 24 hours (configurable) is stale readback, not invalid
science. Historical event times are shown separately. Rendering allowlists
aggregate columns and labels; no private dataset rows, labels, fitting values,
source URLs, filesystem paths, tokens, arbitrary reason text, or lease IDs.
No private source path is embedded in HTML. Exact SHA links the evidence.

```
python -m ape.operational_dashboard_v3 local-pins.json --as-of 2026-12-27T10:00:00Z --output local-dashboard.html
```

The input object maps benchmark/queue/formula/shadow to
{path,sha256,observed_at}. For a numeric benchmark also provide catalog and source_record descriptors each {path,sha256}; if both absent, display metadata-only without benchmark counts. The B/F verifier checks actual catalog, forecast, score, timestamp and reconciliation consistency without refitting. Omit missing sections. Use UTC. Output is a new
static HTML artifact; open locally in a browser. No automatic refresh,
network UI or deployment. Separate render_html callers must pass the independently retained derived dashboard SHA pin; strict count, state and freshness invariants reject re-sealed impossible projections. Invalid digest or inconsistent receipt refuses;
never silently replaces evidence.

P179: pure freeze_pair accepts exact pinned synthetic V2 and V3 run and config
hashes, single shared binary origin, shared actual admitted source and baseline,
and actual fitted native V3 candidate. Rejects fallback/legacy attribution,
foreign source, mismatched snapshots, missing candidates, wrong config and
tamper. Synthetic origin timestamp precedes target; the existing #70 shadow
contract handles missing, not-due, future availability, revisions and exact
duplicates. No real or independently timestamped forecast created, no live
label query, no ledger, no production effect. A frozen bridge hash and original
run payloads are required for reproducibility. Reconciliation projection is
not a native M12 receipt. No gate advancement.

```
python -m unittest tests.test_operational_dashboard_v3 tests.test_shadow_walk_v3 -v
```
