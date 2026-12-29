# Research Console V2 — local historical only

The six-section local Tk interface calls exactly `ape.probability_question_v2.ask`, the same evaluator used by the CLI. It does not start a daemon/server, scheduler, future forecasts, or any new source acquisition. Pass the frozen allowlisted source pack and a dedicated local job directory:

```powershell
python -m ape.research_console_v2 --data-dir C:\path\data --job-dir C:\path\jobs
```

Question submission is a single bounded worker. The submit button is disabled while it is in flight; optional status read delegates `run=False`. Repeating a terminal question relies on the existing shared evaluator's exact job identity/idempotence; the UI has no independent queue or retry. UNKNOWN/error is not evidence that START never happened — reconcile the underlying supervisor ledger. Do not close an in-flight worker or blindly resend. The receipt view renders the exact JSON result without opening arbitrary executables or following links.

The four summary tabs inspect dedicated question-ledger filenames and optionally explicitly supplied historical Supervisor V2 ledgers (`--historical-ledger PATH`, repeatable, at most 32). A single SQLite read-only transaction invokes the existing Supervisor manifest/event and native receipt verifier. Queue, actual completed fits, errors, active/next job, source provenance, paired formula/model scores, and actual MEMORY receipts are displayed with the checkpoint hash and local read/file timestamps. No operator-wide worker or source-authentication claim is made; absent MEMORY is unavailable, not zero effect. Old code fingerprints are stale/unverified; no replay or repair. Only select public historical/fixture ledgers, never prospective or private custody. Refresh reads these local ledgers only. An expired active lease is displayed as derived EXPIRED_UNRECONCILED_NO_REPLAY without changing the stored RUNNING queue status or calling resume. Unknown-effect failure reason is categorized without emitting lease tokens or caller exception details; resource references are represented by existence, not raw text. A missing/corrupt manual JSON renders UNAVAILABLE separately while verified entries remain available. Receipt export and UI re-enable precede optional summary refresh. Separately the tabs render explicitly supplied (unverified) read-only JSON records via `--research-summary` with optional keys `research`, `capabilities`, `learning`, `data`, each containing exactly `text` (string) and `receipts` (array of strings). Missing means UNAVAILABLE. The prospective tab displays only original Cycle 1 receipt information; it never accesses the observer or outcome.

Optional actual GUI smoke: `--demo-question QUESTION --result-out NEW_PATH --exit-after-result`. The output is exclusive-create; don't reuse it. Tk availability is needed locally for GUI execution but is not required by headless tests. A technical job receipt is not scientific or production promotion.

## P360 REAL26 opt-in research view
Baseline remains the default; the historical research mode explicitly delegates to the same opt-in evaluator, not a new scheduler. Preview shows normalized semantics and clarification alternatives before confirmation, and a change to question, mode or transfer reference requires a new preview. The GUI read-status action binds the last submitted question, mode, preview and transfer reference; it never starts work. An explicit --mode research selects the research route for the one-time local demonstration. --freeze-ref is an external preregistered transfer reference, not a claim of validation. The research tab exposes actual verified G1/G2/G3/MEMORY stage receipt IDs, elapsed time, selected candidate and recorded decision if available; absent stages are unavailable and running effects unreconciled. Numeric claims remain retrospective only. Raw lease fields and arbitrary exception details never appear in rendered output; exported GUI readbacks omit lease fields. Manual summaries remain distinct.

For an explicit continuation, the optional research freeze field is JSON, not a bare URL. Supply the externally recorded `url`, `job_id`, `checkpoint_sha256`, and `hypothesis_sha256` for the exact WAIT_DATA ledger. The console never fills missing pins, and the evaluator verifies them. The same entry point provides CLI-only mode via `--question QUESTION --mode research [--read-only] [--freeze-ref JSON]` or the default baseline mode. `--read-only` cannot start a job; unresolved preview returns without dispatch. Failure reason details are redacted from rendered and exported console results, not mutated in the ledger.

## P390 REAL32 historical paired and dialogue view
Default baseline remains unchanged. Choose `paired` explicitly in GUI or CLI (`--question QUESTION --mode paired`); this calls the same receipt-bound paired evaluator, never a transfer benchmark or extra scheduler. It presents p_baseline and p_candidate for the same event, origin, horizon and historical source, with null reason if unavailable. Numeric display verifies finite range, baseline parity, exact event fingerprint and native receipt/checkpoint. Memory and calibration provenance are shown in shared evaluator JSON; separate read-only ledger snapshot verifies only native receipt and does not claim the candidate p is a separately persisted native result. Manual summaries are not verified evidence. `--reply TEXT` (repeatable) or GUI short-reply control uses the shared dialogue API; a changed question requires a new exact confirmation via current dialogue state. Stale or cancelled dialogue cannot start any job. GUI and CLI share the evaluator; read-status retains prior submitted intent.
## P420 REAL38 explicit research selection
Baseline, historical paired comparator, and transfer modes remain unchanged. Opt-in mode `paired_research` delegates once to the receipt-bound query evaluator with research selection enabled. It shows empirical p, uncalibrated recent8, calibrated recent8, selected model/p with explicit reason, Memory called/not-called and changed/unchanged, OOS Brier adverse warning and source/proxy lag. No candidate default promotion. Pair and additive selection/route digests are checked independently for event, source, cutoff, horizon and terminal receipt; selection availability cannot exceed cutoff. OFF/ON Memory comparison retains the same history and native comparator probabilities. Missing inputs return null and explicit reason. For supported HCMC ERA5 grid weekly historical rain, ICT local midnight is +07, not UTC midnight, and a daily-model candidate remains unavailable rather than fabricated. Verified ledger snapshot remains native evidence, not a separately persisted selection/Memory projection. Manual text stays unverified.

## P1200 offline pinned historical evidence table (opt-in)
Supply three separate trusted local inputs (the expected manifest hash must be pinned
independently, not copied from an untrusted manifest). GUI shows the same read-only
JSON as the CLI, without invoking the question evaluator or opening any ledger:

```powershell
python -m ape.research_console_v2 --bundle-manifest C:\path\manifest.json --bundle-pin INDEPENDENT_SHA256 --bundle-table C:\path\events.json --bundle-cli
```

Omit --bundle-cli to open a dedicated disabled-text GUI. Do not combine with any
existing question/proposal/demo/summary options. The default Console behavior is
unchanged. No URL retrieval, job, token or forecast ledger writes.

Manifest schema APE.HistoricalEvidenceBundle.v1 contains exactly schema,
table_sha256 (lowercase SHA256 of exact file bytes), table_bytes, and domain_counts
(object keyed by domain). Version 1 supports the P1100 historical evidence row
schema (energy, coastal, DOL_vintage, rain, geomag); its exact row fields are in
ape.historical_evidence. It refuses wrong hashes, duplicates, malformed IDs or
domain bindings, future cutoffs/availability, missing mandatory fields, probabilities
outside [0,1], and populated unavailable A2/A6/A7. Null labels remain UNKNOWN,
not negative events. Legacy rows have no independently verified vintage time:
missing availability is UNKNOWN; supplied dates alone are at most PROXY. Source
hash/version may be null; this is not source authentication. For DOL provenance-only
rows and rare-event studies do not infer common-arm probabilities. Named rare-event
probabilities remain distinct. Actual FN/FP and intervals stay null when thresholds or
uncertainty evidence are absent. Separately, a clearly labeled diagnostic at p >= .5
counts TP/FN/FP/TN on each arm's known labels, not the original alert policy. The
A1 matched subset delta is descriptive, not scientific acceptance. Energy regions
are generic safe ID tokens bound to the site, with legacy peakq90 event semantics;
coastal station IDs must match the site; legacy DOL, rain and geomag IDs bind to
US, Houston and planetary_K respectively, and DOL targets are GT0 or GE5PCT.
The event day is parsed from its actual ID field. Supplied cutoff UTC day may
not follow event day; supplied maturity UTC day may not precede event day or
the cutoff instant. Revision label pairs are DOL-only. Null values remain null.
Version 1 is not a universal future
P1200 format. Local path links/reparse points, network drives and device paths
are refused. Statistics are descriptive per domain and per arm
on rows with both p and y; no pooled or comparative inference. The hash pin proves
integrity relative to caller trust, not scientific validity. No raw evidence files
should be committed.
