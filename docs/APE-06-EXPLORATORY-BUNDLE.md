# APE-06 exploratory Mega 6/45 bundle verifier

The pure local API `ape.mega645_bundle.verify_draw_bundle(manifest, raw_bytes)`
validates caller-supplied bytes. It performs no acquisition, file/network
access, redistribution, draws analysis, forecasting or betting. Do not
supply real data before independently verifying source rights and mode of
collection. All test rows are fabricated. The generic scalar dataset
schema is unchanged.

One manifest represents one product and one externally identified rule
version. It supplies `version=APE.Mega645Bundle.v1`,
`product=MEGA_6_45`, `rule_version`, `cutoff`, `raw_sha256`,
`source_ref`, `rights_scope=LOCAL_EXPLORATORY_ANALYSIS_ONLY`,
`rights_evidence_ref`, `inventory_ref` and `inventory`.
References are bounded opaque evidence identifiers known to the operator,
not URLs, credentials or embedded evidence. The inventory enumerates the
entire claimed interval of sequential five-digit draw IDs in order,
explicitly including any omissions. Each item has `draw_id` and
`gap_evidence_ref`: null for a required row, or a source reference for a
documented gap. Inventory scope, gap cause and external rule boundaries
must be verified separately. Use separate reviewed bundles when a rule or
calendar invalidates this contiguous-ID model. Never manufacture draws.

The raw bytes are bounded UTF-8 JSONL. Each row contains `draw_id`,
`revision`, `event_at`, `available_at`, `numbers`, and `source_ref`.
The six numbers are an unordered set of distinct integers; different
draws may legitimately repeat the same set. Timestamps must be explicit
UTC Z and known, with event at or before publication and publication at
or before cutoff. Do not substitute ingest time for unknown publication.
Draw events increase by ID within the bundle; revisions are 1-based
contiguous per draw, retain the event and strictly increase publication
time. Build a separately frozen raw as-of snapshot rather than including
a future correction in an earlier bundle. No numbers or references are
emitted by the verifier.

Passing means bytes match the supplied hash and metadata assertions are
internally consistent. The report binds the raw byte hash and canonical
`manifest_sha256` separately. Reordering object keys does not change that
manifest digest; different accepted assertions are bound to different
digests, without echoing the references or numbers. A rights pointer is not a grant, a hash is not
source authentication, and a claimed publication instant is not
independent point-in-time proof. Unknown rights or unavailable publication
metadata is rejected locally; supplied assertions still require independent
verification before scientific use. G06 remains WAIT.
