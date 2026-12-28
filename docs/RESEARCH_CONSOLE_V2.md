# Research Console V2 — local historical only

The six-section local Tk interface calls exactly `ape.probability_question_v2.ask`, the same evaluator used by the CLI. It does not start a daemon/server, scheduler, future forecasts, or any new source acquisition. Pass the frozen allowlisted source pack and a dedicated local job directory:

```powershell
python -m ape.research_console_v2 --data-dir C:\path\data --job-dir C:\path\jobs
```

Question submission is a single bounded worker. The submit button is disabled while it is in flight; optional status read delegates `run=False`. Repeating a terminal question relies on the existing shared evaluator's exact job identity/idempotence; the UI has no independent queue or retry. UNKNOWN/error is not evidence that START never happened — reconcile the underlying supervisor ledger. Do not close an in-flight worker or blindly resend. The receipt view renders the exact JSON result without opening arbitrary executables or following links.

The four summary tabs inspect dedicated question-ledger filenames and optionally explicitly supplied historical Supervisor V2 ledgers (`--historical-ledger PATH`, repeatable, at most 32). A single SQLite read-only transaction invokes the existing Supervisor manifest/event and native receipt verifier. Queue, actual completed fits, errors, active/next job, source provenance, paired formula/model scores, and actual MEMORY receipts are displayed with the checkpoint hash and local read/file timestamps. No operator-wide worker or source-authentication claim is made; absent MEMORY is unavailable, not zero effect. Old code fingerprints are stale/unverified; no replay or repair. Only select public historical/fixture ledgers, never prospective or private custody. Refresh reads these local ledgers only. Separately the tabs render explicitly supplied (unverified) read-only JSON records via `--research-summary` with optional keys `research`, `capabilities`, `learning`, `data`, each containing exactly `text` (string) and `receipts` (array of strings). Missing means UNAVAILABLE. The prospective tab displays only original Cycle 1 receipt information; it never accesses the observer or outcome.

Optional actual GUI smoke: `--demo-question QUESTION --result-out NEW_PATH --exit-after-result`. The output is exclusive-create; don't reuse it. Tk availability is needed locally for GUI execution but is not required by headless tests. A technical job receipt is not scientific or production promotion.
