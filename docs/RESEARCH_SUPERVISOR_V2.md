# Bounded Research Supervisor V2

One versioned local research batch on the existing PR72 two-table SQLite
layout, distinct from V1; no scheduler or global registry. Only count targets
with one declared definition are admitted in this slice; multiple series and
horizons use the existing V3 walk-forward target keys. Public raw and source
registry binding checked with V1 source helper at init and B admission; no URL
fetch. Source authenticity, independent source family and declared chronology
remain separately verified by owner protocol; no hidden/production data.

G1 is **development only**: all scored A cases are used for selection and are
not an independent scientific test. G2 compares actually predicted complete
matched candidates against empirical baseline and chooses the strongest
positive development signal under frozen minimum-pairs/gain criteria. No
candidate -> REJECTED, no forced transfer. G3 requires an externally retained
G2 checkpoint pin, predeclared B URL, distinct source bytes, same target
definition/shape/horizons/options/config, exact selected candidate and
exact B source-family/dataset/cohort/transform semantics, one predeclared score group,
full origin grid, count, disjoint period, exact target start/width and static revision availability lag and external freeze reference plus exact
checkpoint and hypothesis digest. G1 may technically score multiple groups; G2
selects only the predeclared group. Root must record protocol before acquiring B; local digest
is not timestamp proof. Source B is never present at G1/G2. MEMORY preserves
both outcomes and hypothesis, no formal gate promotion. G3 pair gain and
coverage are descriptive; uncertainty, adverse regimes, and independent
scientific validation remain separate. Fallback is not candidate success.

One active START/lease, conservative jobs/fits/cooperative seconds charged
before work. Explicit pause prevents future reservations; expired START
transitions UNKNOWN, no replay. Source/report validation reconstructs V3
issuance/forecast/pair arithmetic without fitting, checks code and attempts.
Readback reconstructs id/parent/order/hash and hypothesis/selection. Caller
retains exact checkpoint pins. Local tamper defense is not independent
attestation. Elapsed/cpu recorded per completed job; unresolved fit/runtime
unknown, no fabricated measurements. Limits cooperative, not OS CPU/RAM
enforcement. P185 actual proof requires acquired public A/B plus external
pre-freeze receipt and no outcome use in selection. No changes to V1,
scorer, gate, defaults or prospective commitments.

CLI:
python tools/run_research_supervisor_v2.py init --queue batch.sqlite --payload A.json --source A-source.json --memory memory.json --transfer transfer.json --budget budget.json --seconds seconds.json --raw A.zip
python tools/run_research_supervisor_v2.py run --queue batch.sqlite --pin <checkpoint>
python tools/run_research_supervisor_v2.py pause --queue batch.sqlite --pin <checkpoint>
python tools/run_research_supervisor_v2.py resume --queue batch.sqlite --pin <checkpoint>
python tools/run_research_supervisor_v2.py attach --queue batch.sqlite --payload B.json --source B-source.json --raw B.zip --freeze-ref <external-public-preregistration> --freeze-hypothesis-sha256 <hypothesis> --pin <G2-checkpoint>
python tools/run_research_supervisor_v2.py receipts --queue batch.sqlite


## Fresh bounded technical mode and explicit amendment mode (follow-on)

A new technical manifest reuses the same loop_manifest/loop_events schema and
one active lease. It never changes an old V2 transfer manifest or V1. Existing
V3 accepts multiple target kinds, series and horizons; each technical job
admits one registry-bound target definition, may contain multiple keys, and
returns V3 grouped scores separately. Supply a list of independent payloads
with exact raw-bundle source records and dependencies preceding children.
Job identity binds source, payload, dependency IDs and reserve. A separate canonical\nscientific fit-intent digest excludes display/transport/target-revision ID aliases,\nnormalizes candidate roster order and observations; duplicate fit intent refused\nindependent of job name, byte/provenance aliases or dependency/reserve. Deterministic
selection follows frozen order among dependency-ready jobs fitting the
remaining jobs/fit/time cap. No global score pooling or scientific transfer.
Known resource observation of zero available workers or zero sampled free
memory yields WAIT_RESOURCE before START; other memory observations are
descriptive only, UNKNOWN is not an extra gate. One lease is deliberate, not
concurrent fitting or OS CPU/RAM enforcement. Expired/failed START becomes
UNKNOWN without replay; independent eligible jobs may continue, children
of unresolved parents do not. Checkpoint shows observed resource, measured
completed fits/runtime and reservations separately. No source download or
scheduler. Synthetic tests use reserved example.invalid provenance, explicitly
fixture-only rather than authentic public data.

A distinct opt-in fresh amendable transfer manifest allows a single typed
AMEND_TRANSFER event only after G2 freeze and before B attachment/START.
Old strict manifests refuse this event. At creation pin expected B source
license and availability-verification convention in addition to other
existing B semantics. Amendment declares exactly the old/new transform SHA,
original raw SHA, corrected payload/source SHA, G2 checkpoint and hypothesis
SHA, independently reviewed equivalence-witness digest/reference, and external
amendment reference. It must be preregistered before any B scoring. Attach
checks exact original raw bytes and corrected payload/source pins, unchanged
candidate, option/definition/series/target/period/start/width/static revision
timing, source semantics except transform ID, rights/availability convention.
The caller retains and verifies the actual external witness; local digest
checks do not establish signature, reviewer independence, semantic equivalence
or chronology. No automatic permission to alter data, no arbitrary code,
no migration or replay of existing frozen ledger. Runtime fingerprint remains
exact-checkout only; historical ledgers are readable in retained original
source, not silently rewritten. Tests cover positive synthetic amend/attach
and rejections of old manifests, wrong hypothesis, duplicate amendment and
changed payload.

CLI:
python tools/run_research_supervisor_v2.py init-tech --queue tech.sqlite --items items.json --budget budget.json --raw-paths raw-paths.json
python tools/run_research_supervisor_v2.py run --queue tech.sqlite --pin <checkpoint> --resource-observation resource.json
python tools/run_research_supervisor_v2.py init ... --allow-transform-amendment
python tools/run_research_supervisor_v2.py amend --queue amend.sqlite --pin <G2-checkpoint> --amendment amendment.json
python tools/run_research_supervisor_v2.py attach ... --freeze-checkpoint-sha256 <G2-checkpoint> --pin <post-amendment-checkpoint>
