# V3 offline research loop (P142–145, technical exploratory only)

This additive local batch queue uses the existing M12 memory retrieval and
exploratory receipt contract. It is not a global research registry, validator,
scheduler, native runtime orchestrator or authorization service. The original
coordination record remains #13. Existing V1/V2 APIs, scorer and prospective
commitments are unchanged. One private queue file is the custody boundary for
one explicitly frozen batch. Copying or creating another independent queue is
not global deduplication.

## Freeze and dispatch

Use `prepare_batch(memory, batch_budget, tasks)` to structurally verify existing
research memory and call its existing deterministic proposal ranker. A task
contains the existing proposal shape, a falsifiable hypothesis, a protocol,
constraint provenance (kind/source/rule), priority impact/feasibility/risk,
cost units, execution scope, waiting reason and reopen condition. Priority
combines declared ordinal information/transfer/cost, impact, novelty,
feasibility and risk; stable ID breaks ties. These are advisory local budget
units, not measured monetary cost or scientific expected utility.

Stable hypothesis identity is a fingerprint of normalized context, explicit
hypothesis and protocol commitment, not a proposal label or priority. Exact
duplicate identity within a batch is refused. An explicit prior context/receipt
replay key plus no stated material novelty is skipped, not executed; a same
context with a materially new stated hypothesis is not automatically a duplicate.
This compares explicit immutable references, not semantic equivalence or a
proof of novelty. The existing memory provenance distinction remains:
structural references are not archive attestation, nor original-study evidence.

The only executable protocol is an exact in-code public synthetic fixture
from `fixture_protocol("NEGATIVE_BINARY_V1")` or `"POSITIVE_BINARY_V1"`.
It binds source labels/digest, deterministic no-seed fixture, disjoint fixed
train/test positions, baseline, model, Brier/log-loss and epsilon, budget,
falsification and stop. The pure fixture fits the training-label rate then
computes held proper loss using existing scorer. It returns the existing
exploratory receipt, or unknown on failed/ambiguous invocation. No provider,
arbitrary user callable, dynamic import, shell command, external acquisition,
hidden data or live/preexisting prospective operation can be dispatched.
A differently labelled protocol or EXTERNAL_OR_UNKNOWN scope is retained
as REFUSED, not a permission request. No scientific gate or predictive edge.

## Durable one-batch lifecycle

`initialize_batch(path,memory,budget,tasks)` uses exclusive local file creation
and atomic SQLite manifest initialization. Reopening identical intent is
idempotent; different manifest or incomplete/unrelated existing file is refused.
Do not clear an incomplete file automatically. Manifest contains frozen memory
and tasks with deterministic hash; local storage only. SQLite synchronous FULL
transactions and BEGIN IMMEDIATE serialize reservation and append event writes.
START reserves cost before fixture invocation, then COMPLETE persists a
validated receipt. The event chain is revalidated on every read and terminal
receipt is checked against deterministic pure fixture score recomputation;
this verification is not a new executor invocation. Recomputed incorrect
receipt hashes do not authorize a forged metric. Hashes and local database
contents are not independent execution attestation: a privileged writer able
to replace/truncate the whole local history can undermine custody; retain the
actual checkpoint and original file privately. No general tamper-proof or
independent timestamp claim.

WAITING records retain reason/reopen condition and are skipped, not auto-opened.
Only exact fixture protocols marked ready with material novelty are eligible.
Budget is reserved and never refunded for unknown effects, even if the fixture
did not run. If a caller crashes after reservation, the START event persists.
Use explicit resume only after earlier caller is stopped:
`run_batch(path,recover_interrupted=True)` appends UNKNOWN_EFFECT for remaining
START, never retries it, and continues unrelated eligible work. Normal run
does not infer the state of another running process. Concurrent reservations
are atomic, but do not use recovery on a live caller; a late completion would
be refused. COMPLETE/UNKNOWN are terminal. Waiting, duplicate, refused and
over-budget items do not invoke executors. A finite step limit checkpoints the
batch, not a new schedule. No automatic grant, retry, research approval,
default/model or formal gate promotion.

## Explicit CLI

```
python tools/run_research_loop_v3.py init --queue private.sqlite --memory memory.json --tasks tasks.json --budget 3
python tools/run_research_loop_v3.py run --queue private.sqlite --steps 1
python tools/run_research_loop_v3.py inspect --queue private.sqlite
python tools/run_research_loop_v3.py resume --queue private.sqlite
python tools/run_research_loop_v3.py demo --queue demo.sqlite --memory memory.json
```

The demo requires a fresh queue file via atomic exclusive creation; it refuses
any existing queue (including identical intent). It uses ordinary run for
continuation, never recovery. Only explicit resume marks interrupted starts,
and only after the operator knows the earlier caller is stopped.
The demo loads actual supplied memory, identifies an explicit prior replay,
skips a waiting item and an external refusal, runs negative/positive synthetic
fixtures separately, preserves adverse evidence, shows one-step checkpoint and
resume without duplicate invocation, and reports budget exhaustion. Repeated
resume gives identical terminal checkpoint. Tests additionally interrupt before
or after fixture calculation, verify charged UNKNOWN/no retry, and reject wrong
protocol, malformed ledger, forged receipt with recomputed hash, and duplicate
hypothesis identity. This is a technical fixture only; no actual autonomous
background process, held-out validation or source authority.
