# Hypothesis Graph v1 · research-only advisory projection (P186–189, P201)

Existing `ResearchMemory.v1` remains the reference inventory. Existing
Supervisor/Loop SQLite receipts remain the durable work records: this module
does not add tables, storage, worker, registry, scheduler, or any ability to run
a job. The caller may pass an observation projected from verified receipts, in
a bounded packet with an external expected digest. The module validates
structure and this pin, not remote authenticity, chronology, independent
holdout custody, or scientific strength. Metric values and flags are
caller-declared; verify the source artifact before using them. A digest
cannot certify that a flag is truthful.

`propose_hypotheses(memory, observations, expected_memory_sha256=...,
expected_observation_sha256s=[...])` uses existing exact Memory validation,
proposal ranking, and replay keys. Each observation has typed identifiers for
dataset/feature/model/experiment/protocol/evidence, count and six optional
metrics, explicit scope, and critic flags. Zero pairs cannot claim metrics.
A missing metric is null rather than zero. Six rule templates propose
falsifiable questions concerning dispersion, class gap, drift, cycle,
coverage or transfer. Departure is only a reason to ask a new question, not a
statistical cutoff; null and unknown are not converted into demonstrated
signals. Each proposed hypothesis identifies its null, falsification and
decision that could change.

Graph nodes have stable content-derived IDs, edges sorted deterministically.
Dataset→feature, feature/observation→hypothesis→model→experiment→evidence,
with prior Memory receipt links. Existing receipts may be favorable,
unfavorable or ambiguous; reference text is retained rather than relabeled
as causal proof. Model/source and observation identities are independently
pinned declarations. Reject repeated semantic experiment identities even
if renamed/resealed. Prior same-context without material novelty goes
to REVIEW_DUPLICATE and existing replay key; same-context with novelty goes
to CRITIC_REVIEW, never bypass on a claim. NEW_ADVISORY is only a recommendation
for a separately authorized experiment, never an execution permission.
Critics include baseline, leakage, sample scope, multiplicity, preserved
negative evidence and independent counterevidence. Adverse/unknown flags
force critic review; they are not mandatory new scientific gates. The
ordinal priority combines existing Memory score, novelty, decision value,
uncertainty, transfer and cost; explicit components retained, not a learned
utility or authority.

`formula_review(report, expected_report_sha256=...)` keeps domain, regime,
sample count, pre-outcome state availability, uncertainty, drift, adverse
loss, sensitivity and counterevidence pins. Returns REVIEW_REQUIRED whenever
a limitation or adverse signal occurs, otherwise RETAIN_BASELINE_PENDING_EVIDENCE.
No formula is activated and no loss/scorer/default/gate changes.

All returned graph/review digests are integrity only. The module uses no
file/network writes, imports no model runtime and performs no experiments.
Use the existing orchestrator/ledger to record any authorized work and
correlate graph hypothesis ID to a real new job before claiming the graph
caused execution; do not backdate such linkage or treat prior work as a
new trial. No source migration; all prior APIs and frozen scorer untouched.
