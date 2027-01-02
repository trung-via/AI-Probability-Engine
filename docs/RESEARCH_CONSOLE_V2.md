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
## APE 2.0 pinned offline evidence (explicit opt-in)

The legacy --bundle-manifest/--bundle-pin/--bundle-table route still reads
APE.HistoricalEvidenceBundle.v1 unchanged. A separate opt-in command:

    python -m ape.research_console_v2 --ape2-manifest <manifest.json> --ape2-pin <independent_SHA256> --ape2-table <table.json> --ape2-cli

Omit --ape2-cli to show the same JSON in the disabled native Tk Text widget
with a compact section-count header. This mode is incompatible with ordinary
question, data-dir, job-dir, result-out, intent confirmation, research-summary,
and legacy bundle flags. It does not write a job or fetch a source.

Manifest schema APE.ResearchEvidenceBundleManifest.v2 binds exact table bytes
and SHA-256 against an independently supplied manifest digest. Table schema
APE.ResearchEvidenceBundle.v2 includes explicit as_of, versioned, ensemble,
benchmark, optional worksheet and source_receipts. PR97 local path/size/hash
checks are reused; no network path or reparse traversal. A digest establishes
integrity relative to a supplied pin, not external authenticity.

- versioned: immutable VersionRecord fields and record_fingerprint, explicit
  key/cutoff queries for AS_PUBLISHED, AS_OBSERVED, LATEST_REVISED. Preserve
  source-declared PROXY/UNKNOWN/VERIFIED and a missing key; all publication
  authenticity remains externally unauthenticated. Strict cutoff queries
  exclude equality. Explicit conditional_queries only support a clearly
  labelled alternative observation assumption (current value unchanged since
  source-declared publication); their value is always PROXY sensitivity only
  and never strict PIT evidence. Revised/latest values are sensitivity only.
- ensemble: exact synthetic OfflineExpertEnsemble checkpoint and expected
  checkpoint SHA, ordered cutoffs. Restore recomputes all journal effects.
  Query views permit predictions at cutoff, labels/receipt effects strictly
  before cutoff. Show each expert p and effective weight, first-label scores,
  before/after update trace, pending origins, duplicate receipt counts, latest
  revision sensitivity separate from first labels. Snapshot times > as_of
  refuse. No learning or issuance against live model/state.
- benchmark: exact synthetic frozen predictions and first labels, external
  prediction pin and exact released report/diagnostic fingerprints. Recompute
  existing evaluator and CORP/Triptych on common known-label non-abstain rows;
  preserve source group splits, coverage, uncertainty, adverse counts and
  separate NO_ALERT from explicit threshold. All diagnostics retrospective,
  cannot mutate p. Future or premature label/release refuses. This initial
  explicit fixture route intentionally does not admit protected/live labels.
- worksheet: optional APE.OfflineEvidenceWorksheet.v1 with inert source
  references, support/counterevidence, availability claims/cutoff, prior
  knowledge caveat, and exact recomputed review_model_intent_v2 receipt.
  No numeric probability issued, no active-state freshness inference,
  no confirmation authority. PROXY/UNKNOWN/equal/late source evidence stays
  visibly distinct.

No implicit discovery, source authentication, job, label fetch, model
default, scorer, release, forecast or schedule change. For an actual run,
retain caller pins, raw evidence, GUI/CLI projection and tamper rejection.

## NEXT76 pinned KDEN retrospective temperature description (explicit opt-in)

Use the independently verified local raw archive pin (not a fresh download or a
hash derived from the unchecked file). Both questions are returned together:

    python -m ape.research_console_v2 --kden-raw PATH --kden-pin INDEPENDENT_RAW_SHA256 --kden-cli

Omit `--kden-cli` for the native Tk read-only cards and identical JSON body.
Optional `--question` accepts either exact Vietnamese question displayed in the
result. Other modes, jobs, ledger, data-dir, live queries and output write options
are refused. This narrow NEXT76 reader parses the observed 112-byte layout,
station 03017/KDEN/DEN and LST UTC-7 with a separate UTC HHMM check. No general
archive-layout claim. It computes only (2022-05-15 12Z, 2022-05-16 06Z] endpoints;
1,080 candidate minutes and four required preceding minutes, never future values.
Only dry-bulb temperature is used (blank dew or precipitation does not disqualify it).
Temperature-identical duplicates are counted as consensus, conflicting or
invalid temperature and missing minutes exclude affected windows. All ties and
five integer values per tie are returned. An observed maximum is descriptive on
valid windows only, 0 is distinct from null, and the probability remains null
because source integers cannot establish the standard native ASOS Tmax label,
threshold and corresponding predictive distribution. No scorer, scientific
acceptance, issuance, default or schedule change.

### Historical quantile view (opt-in, NEXT86)
The Console can read one archived EuroCOVIDhub-ensemble CSV case (reported
weekly deaths, two-week horizon) with a separate
`APE.HistoricalQuantileView.v1` table and
`APE.HistoricalQuantileViewManifest.v1` manifest. The independent manifest
SHA256 binds the table; the table binds the exact local raw CSV bytes and Git
blob, declared model/commit/path, historical case, query and cutoff. For
example, use the same read-only CLI/GUI renderer with:

```
python -m ape.research_console_v2 --ape2-manifest manifest.json --ape2-pin <manifest-sha256> --ape2-table table.json --ape2-quantile-view --ape2-quantile-raw archive.csv --ape2-cli
```

Remove `--ape2-cli` for the dedicated read-only GUI. No other mode flags,
score, job, default change, ledger or new forecast are permitted. The
reader accepts only declared archive-commit chronology as a proxy, not
independent publication proof. Complete, ordered 23-point nonnegative
quantile grids are required for a matched case; absent cases have UNKNOWN
grid/bracket, not zero probability. The strict-GT bracket is conditional on
generalized-inverse quantile semantics (rounding/conventions may limit it);
no interpolation and the ordinary probability field stays null.
The table uses exactly `schema`, `scope` (HISTORICAL_RESEARCH_ONLY),
`as_of`, `source`, `case`, and `query`. Source keys are `provider`
(European COVID-19 Forecast Hub), `archive`
(european-modelling-hubs/covid19-forecast-hub-europe_archive), `model`
(EuroCOVIDhub-ensemble), `license` (CC-BY-4.0), `commit`, `git_blob`,
`raw_sha256`, `raw_bytes`, `source_url`, `selected_commit_author_at`,
`selected_commit_committed_at`, `observed_receipt_at`, `availability_basis`
(ARCHIVE_COMMIT_TIME_PROXY), and `evidence_ref_sha256` (caller-declared
receipt reference). The case keys are `origin`, `country`, `target`
(2 wk ahead inc death), `target_start`, `target_end`, `horizon` (2),
`unit` (reported_weekly_deaths_count). Query keys are `comparator` (GT),
`threshold` (nonnegative integer), `cutoff` (timezone-aware timestamp).
Dates are ISO calendar dates; the Monday origin and Sunday-to-Saturday
target are date coordinates, not independently established within-day
timing. Both commit timestamps must be strictly before the analytical cutoff
and the cutoff cannot follow target start. The source URL is an inert exact
raw GitHub locator; the reader performs no network lookup.

#### Vietnamese question on an attached historical case (NEXT88)
The dedicated historical quantile GUI displays the pinned model, country,
origin, target week, commit/cutoff and source proxy. Its Tra cứu khoảng
button (or Enter) reads a strict question **on that attached grid**. It
does not start a job, choose another case, reload an archive or change the
source table/manifest. The CLI accepts the same question through the
additional explicit option --ape2-quantile-question (only with all pinned
quantile-view arguments above). Normal --question is unchanged and cannot
be combined with this option.

Supported whole-question templates (country code and dates must match the
attachment; exact model/variable/unit, nonnegative integer strict GT):
- Theo EuroCOVIDhub-ensemble, kỳ 2022-09-05, quốc gia PL, tuần kết thúc 2022-09-17, xác suất số ca tử vong báo cáo lớn hơn 150 là bao nhiêu?
- Xác suất số ca tử vong báo cáo vượt 150 là bao nhiêu?

"Lớn hơn", "vượt", "trên" are strict GT; optional "ca" after the integer
is allowed. Short form requires the explicit attached case. No free-form
extraction, implicit source selection or conversion of negation/GE,
conditions, additional thresholds, unsupported units, aliases or mismatched
case. A rejected query clears the answer bracket; an absent case remains
UNKNOWN/ABSTAIN. APE.HistoricalQuantileQuestionView.v1 binds exact utterance,
typed GT threshold, parent projection, manifest/table, raw/source/commit,
case and cutoff; parent threshold is identified separately, never reused
for a rejected question. The output bracket is conditional on the native
quantile grid and its convention; no exact probability, no forecast
issuance and no scientific or source-authenticity claim.

#### Archived FluSight admissions view (NEXT91)
Separate opt-in --ape2-flusight-quantile-view with the same explicit
--ape2-manifest, --ape2-pin, --ape2-table and --ape2-quantile-raw arguments,
using APE.FluSightHistoricalQuantileView.v1 and
APE.FluSightHistoricalQuantileViewManifest.v1. No ECDC metadata substitution.
The source is CDC FluSight Forecast Hub / cdcepi/FluSight-forecast-hub /
FluSight-ensemble / CC-BY-4.0 with the same source receipt fields and exact
model-output path. Only target wk inc flu hosp, native reference_date
Saturday, location string 2-digit code (preserve leading zero), horizon 1,
target_start Sunday and target_end_date next Saturday, unit
confirmed_influenza_hospital_admissions_count. Both commit timestamps
strictly precede the caller analytical cutoff, itself strictly before target
start. Commit dates may precede reference date; no independent publication
or official deadline claim. Only declared archive proxy. Unrelated native
peak/rate/categorical output rows are not selected, and no arbitrary target
or horizon is inferred. All 23 required quantiles for exact key must be
finite, nonnegative, ordered and unique. Missing case is UNKNOWN.

The dedicated Vietnamese question option and GUI entry accept only the
attached admissions unit, e.g. "Theo FluSight-ensemble, kỳ 2025-11-22,
mã địa điểm 04, tuần kết thúc 2025-11-29, xác suất số ca nhập viện do cúm
đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?" (one line), or the attached
short form beginning "Xác suất số ca nhập viện do cúm đã xác nhận báo cáo".
Death wording, mismatch, GE/negation and unsupported conditions do not
produce a bracket. No source lookup, model fitting, exact p, job, forecast
issuance or ordinary question route. Original ECDC view/grammar unchanged.

#### Explicit historical GUI case selector (NEXT93)
For two to eight already acquired, independently pinned local case
attachments, repeat the GUI-only option --ape2-case with five arguments:
ADAPTER MANIFEST PIN TABLE RAW (ADAPTER is ecdc or flusight). Example:
python -m ape.research_console_v2 --ape2-case ecdc ecdc-manifest.json <pin-E> ecdc-table.json ecdc-raw.csv --ape2-case flusight flu-manifest.json <pin-F> flu-table.json flu-raw.csv

Each attachment is verified by its existing reader before the window opens;
invalid/crossed/duplicate logical case tuples fail closed. No registry,
bundle file, directory scan, source lookup or persistence. Initially no
case is selected and query entry/button are disabled. Select explicitly
in the read-only combo: the pinned model, location, date/unit, commit and
cutoff are displayed; switching clears the old entry and answer and shows
the source-specific template. Then enter and submit a new question. A
different case named by the question does not switch attachments. Missing
case remains UNKNOWN. Each answer derives only from the selected in-memory
parent with unchanged provenance; no raw reread, job, exact p, forecast or
promotion. This mode cannot be combined with any ordinary, one-case,
bundle, KDEN or other CLI mode. Existing single-case use is unchanged.

## APE Intelligence 3.0 case view (explicit pinned, read-only)

This opt-in view compares supplied historical DEV-only model and Memory receipts; it does not
fit, issue, consult a source, execute a job, select a model, change defaults, or advance a gate.
It rejects mixed modes (including explicit `--mode baseline`), missing or changed local bytes,
unknown/held scope, duplicate case/model/cutoff identities, future labels, and future, immature,
self, duplicate or overlapping donors. Caller supply of authorized research files and an independently
recorded manifest SHA is required; pins authenticate local bytes, not the truth of source claims.
The CLI and Tk view present the same projection. Historical labels never turn a missing probability
or outcome into 0.

```powershell
python -X utf8 -m ape.research_console_v2 --ape2-intelligence-case --ape2-manifest MANIFEST.json --ape2-pin MANIFEST_SHA256 --ape2-table TABLE.json --ape2-cli
# Same verified result, local Tk read-only display:
python -X utf8 -m ape.research_console_v2 --ape2-intelligence-case --ape2-manifest MANIFEST.json --ape2-pin MANIFEST_SHA256 --ape2-table TABLE.json
```

Manifest uses the existing exact local reader with schema `APE.IntelligenceCaseViewManifest.v1`,
`table_bytes` and `table_sha256`. Table schema `APE.IntelligenceCaseView.v1` contains
`scope` (only `SYNTHETIC_FIXTURE` or `PUBLIC_DEV_EXPLORATORY`), historical `as_of`,
`cohort_sha256`, `display_scope` (EXCERPT or COMPLETE), `rows`, and `score_uncertainty`. Scope is explicitly declared, not independently
authenticated. A row binds case/event/domain/split, source reference/hash, model ID/hash,
receipt hash, issue/cutoff/target interval/fit cutoff, fold, latency, raw A and fixed B probabilities,
reason, fallback, historical label/receipt/maturity, Memory C/D, optional point interval and canonical
`row_sha256` (existing `ape.core.fingerprint` of all original row fields excluding the pin).
The field names and a labeled three-case synthetic fixture are executable in
`tests/test_intelligence_case_view.py`. In fixtures split is `FIXTURE`; in public exploration
split is `DEV`. Only explicit probabilities are shown. An unknown label leaves actual A/B in place
but computes no Brier difference.

Memory C/D are independent from the fixed model: donor records include identity, domain, split,
source/receipt SHA, target interval and label availability; same-domain C and cross-domain D
must match the declared arm. Donor availability is strictly before the prediction cutoff.
`NOT_RUN` requires an empty donor list and exact B fallback; its Memory effect is null, not
measured zero. `APPLIED` requires an evidence hash and eligible donors, but is still a caller-bound
historical comparison. A known outcome allows arithmetic Brier delta and adverse flags.
Point uncertainty is explicitly null unless a probability interval with method/receipt is supplied.
`score_uncertainty` records separately supplied aggregate B-A/C-B/D-B Brier differences, paired n,
intervals and receipt hashes, never a per-case interval. A NOT_RUN score has null values and
cannot be presented as zero effect. A NOT_RUN aggregate cannot contradict displayed same-model
APPLIED cases with known outcomes. For a complete display or when the displayed scored rows
already cover its paired count, the reader requires a measured branch for Memory and checks the
supplied arithmetic mean Brier difference against those cases. An EXCERPT may legitimately display
fewer cases than the aggregate paired count; its interval remains caller-bound and is not
reconstructed from a subset. No scientific promotion occurs in this view.

## Intelligence 3.1 — Console V3 / internal read-only API

Explicit independent manifest SHA pin and local table only; legacy Intelligence3 view unchanged.

```console
python -m ape.research_console_v2 --ape3-intelligence-case --ape2-manifest PATH --ape2-pin SHA256 --ape2-table PATH --ape2-cli
```

Omit `--ape2-cli` to open the same projection in the Vietnamese Tk window. Internal Python API:
`ape.research_evidence_v2.read_intelligence31_case_view(manifest_path, expected_manifest_sha256, table_path)`.
Only the explicit four evidence inputs and optional CLI flag are accepted; no mixed runtime flags.
Manifest schema `APE.Intelligence31CaseViewManifest.v1` is the existing pinned table shape
(schema, table_sha256, table_bytes). Table schema `APE.Intelligence31CaseView.v1` carries scope
(`PUBLIC_DEV_EXPLORATORY` or `SYNTHETIC_FIXTURE`), as_of, cohort_sha256, display_scope, task,
rows and scores. Task describes task_id, family, event_definition, source_version and availability_basis.
Each row contains a separately pinned legacy DEV/fixture case, source_vintage and optional source_available_at,
candidate E/F evidence (status, probability, reason, receipt_sha256), optional alpha (value, fit_cutoff, support_n,
reason, receipt_sha256), router decision (status, selected, probability, reason, receipt_sha256) and outer row SHA.
A historical E must leave interior A unchanged; at exact A=0/1 it must equal frozen B, or equal raw
under explicit B fallback. An E receipt or matching Router replay is not authority to invent a different endpoint.
F is validated against A + α(B−A), without fitting alpha.
A nonzero alpha requires fitted B and positive support, with declared fit cutoff no later than row cutoff.
Legacy B raw fallback is exposed as an explicit fallback_probability, never as a measured B probability.
The nested V3 case retains fallback provenance but nulls its B−A delta/adverse when B was not run;
the legacy V1 projection is unchanged.
Router NOT_RUN has null selected/probability/receipt; historical replay must bind a supplied candidate; raw fallback
preserves exact A including null or 0. Memory C/D donor scope remains fixed B, not a router effect; NOT_RUN returns
no measured effect. Scores carry paired count/requested count, signed candidate-minus-comparator Brier delta,
optional interval and method/receipt (coverage computed only on measured comparisons). Complete cases must match
displayed eligible paired deltas; excerpts may describe a larger caller-pinned cohort and are labeled accordingly.
Intervals are aggregate score uncertainty, not individual probability intervals. UNKNOWN=null is distinct from 0.
No new model, donor search, job, forecast, default, scorer, publication-time authentication or gate is introduced.
Private actual DEV receipts and synthetic fixture test are separate; no historical comparison implies new Router execution.

## Intelligence 3.2 — published aggregate summary, read-only

The three frozen #13 aggregate receipts are transcribed in
`examples/intelligence32_receipts.json` with exact count, published metric,
comment body SHA256 and published artifact SHA256. They are independent of
the individual-probability Intelligence 3.1 case view. The table pin and
the three built-in published row pins bind the extracts; even a re-sealed
table cannot alter published values or source references. The reader does
not authenticate GitHub, open the referenced artifact, access consumed
p/y, fit a model, or infer that a published receipt existed before a forecast.

```console
python -m ape.research_console_v2 --ape3-intelligence-summary --ape2-manifest examples/intelligence32_receipts_manifest.json --ape2-pin f6cab77f2f7c5eb034b9a99c57084e0154fa955cc1a60f2518585439f4600c87 --ape2-table examples/intelligence32_receipts.json --ape2-cli
```

Omit `--ape2-cli` for the Vietnamese Tk Console V3 view. Internal Python API:
`ape.research_evidence_v2.read_intelligence32_receipt_summary(manifest_path, expected_manifest_sha256, table_path)`.
The three cases are W04 Oct–Nov Tmin ([#8274579849](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8274579849)),
W09 June Tmin ([#8278637604](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8278637604)),
and Router v2.2 metadata ([#8277407927](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8277407927)).
W04 reports B's +7.978865% relative Brier improvement; no B−A interval was
published there (the C−A interval must not be substituted). W09 reports
zero events, not unknown event count; event uncertainty is unavailable.
The Router has zero compatible pairs and zero learned decisions in 12
considered metadata decisions. Fallbacks are not learned switches;
unmeasured regret is null, not zero. No original scorer is called; B−A
is simple subtraction of the published displayed Brier numbers, not a
new score. Actual retrospective scores and metadata-only NOT_RUN are
distinguished from a `SYNTHETIC_FIXTURE` scope with null receipt provenance.
No predicted probability, production default change, forecast or job is issued.

## Calibration abstention — published retrospective aggregate receipts

The existing isolated historical aggregate reader now has a dedicated view
for why raw A was kept. It reads the **three exact published receipts**:
INT3.7 Tokyo external outcome aggregate ([#8299328297](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8299328297)),
INT3.8 donor OOF abstention ([#8299863690](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8299863690)),
and its independently scored external aggregate ([#8299960215](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8299960215)).
The source comment body SHA and published artifact SHA are bound by three
built-in immutable row pins in the same manner as the existing Intelligence
3.2 reader. No original p/y, fit receipt files, protected data, or outcome
retrieval is involved. Null means not published/measured; never infer a
missing Brier denominator or class/station statistic. Delta is candidate
minus raw A, so positive means worse.

```console
python -X utf8 -m ape.research_console_v2 --ape3-calibration-abstention --ape2-manifest examples/calibration_abstention_receipts_manifest.json --ape2-pin 5cced01b8c9a6b14cdb32532b3d983539f220b7e38b0e3d799207e49bb2cd8c8 --ape2-table examples/calibration_abstention_receipts.json --ape2-cli
```

Omit `--ape2-cli` to display the identical projection in the dedicated
read-only Tk window. The existing mode guard rejects mixed question, live,
job, scheduler, and other attachment modes. The internal API is
`ape.research_evidence_v2.read_calibration_abstention_summary(manifest_path, expected_manifest_sha256, table_path)`.
The manifest uses existing exact byte length and SHA checks. The three
Vietnamese cards distinguish Tokyo's post-external retain-A decision from
the donor-only INT3.8 frozen SELECT A and the subsequent external
counterfactual check. The third card reports selected=A actual equality,
not learned improvement, and I/S as descriptive only; both uncertainty
intervals include zero. 15 date clusters, retrospective source, no
scientific promotion, default or scorer change. No new probability is
issued, no model fit or score replay, and no new job or service.

### INT3.9 Naha + Nago transport (same calibration-abstention view, v2)

The original v1 example, manifest and three-card projection are unchanged. The v2 body has exactly the same three pinned rows plus one bundled published INT3.9 row with the separately pinned Naha retrospective TEST receipt and Nago forecast-feature coverage receipt. The manifest v1 remains a byte/hash envelope, not a body-version selector. Do not interchange/reseal arbitrary rows. No new CLI mode, model, Memory evaluation, per-case probability/label data, score replay or live forecast.

```sh
python -X utf8 -m ape.research_console_v2 --ape3-calibration-abstention --ape2-manifest examples/calibration_abstention_receipts_v2_manifest.json --ape2-pin 3512538e0ae6512fd64102754650441aec8a09fe9b04026b695a205bcd0fb645 --ape2-table examples/calibration_abstention_receipts_v2.json --ape2-cli
```

Omit `--ape2-cli` for the same dedicated read-only Tk projection. Naha selected A=raw was fixed before TEST; C Brier +2.61% worse, paired CI crosses zero, opposing class harm. Nago cool 4/24 vs warm 24/24 activation measures feature coverage only, not predictive accuracy or independent national validation. Source: [Naha #8301061060](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8301061060), [Nago #8301478088](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8301478088). `probability`, `p_baseline`, `p_candidate` are null; issued/job/default/formal gate flags remain false.
