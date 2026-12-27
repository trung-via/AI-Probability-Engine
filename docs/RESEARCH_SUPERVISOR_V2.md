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
