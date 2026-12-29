# Probability Question V2 (P283–288)

This is a local, bounded, exploratory historical application. It does not query the internet, schedule work, issue prospective forecasts, or promote a model. V1 and Phase 21 scorer remain unchanged.

## Contract and support

`parse_question(question)` produces a status, event and reason. It recognizes accented Vietnamese and normalized spelling, common punctuated city aliases (TP.HCM, TP. HCM), ISO, dd/mm/yyyy, dd-mm-yyyy or 'ngày D tháng M năm Y' retrospective origin, explicit UTC/GMT, one supported place/variable, thresholds > >= < <= ==, inclusive ranges, day horizons 1–31, count at least/exactly/at most, consecutive maximum run length, and sums of precipitation/radiation. Fahrenheit is converted to Celsius, cm to mm; solar daily and period-total units are distinct. Mixed-unit ranges are rejected, and percent/percentage-point are not valid weather units. Unsupported arbitrary words, domains, logical composition, unsupported timezones and currently unsupported conditional, joint (including P(...|...), vừa...vừa structural recognition), waiting-time and quantile estimators must not be interpreted as a numeric answer. Some unsupported formulations are recognized structurally, others require clarification. This is not an unrestricted language parser. Daily source timestamps are UTC midnight, but no as-published vintage has been verified. Accepted as-of range is 2021-01-01 to 2023-12-31; dates outside it do not trigger real forecasts.

`ask(question, data_dir, job_dir, run=True)` is the common CLI/Console callable. When eligible, it constructs binary target windows, uses V2 technical Supervisor with one 60-second job and 2 fits per scheduled evaluation origin at most. Fixed empirical Beta(1,1) and recent8; no candidate selection or default change. Chronological windows anchored at 2016-01-01, stride max(14,horizon) non-overlap, initial train/development through 2019 (eight final development origins); rolling later history, strictly mature prior labels, query label is null. Direct (k+1)/(n+2) cross-check of receipt baseline, publish only historical baseline if n>=20, at least three observed positive and negative, and paired verification exists; rare/unknown cases abstain, no guarantee of calibration or predictive edge. Descriptive Wilson interval is not dependence-aware coverage. Both candidate and baseline paired Brier and adverse count preserved. One exact job identity binds event, code fingerprint, data and budget; `run=False` is read-only, including existing job receipt. No duplicate job invocation after complete or unknown; code changes constitute distinct versions, not automatic replay.

## Input pack

Local folder `sources.json` schema `APE.P300.C.SourcePack.v2`, source key BER/DE_BILT/HCMC; each record contains family, source_url, lag_days, raw array of {file, sha256, bytes}, normalized {file, sha256, bytes}, and normalization metadata. Filenames are basenames only. Normalized UTF-8 CSV has date and supported numeric variable column(s), blank for unknown. Manifest and original bytes must be independently retained; matching local declared digest is not remote authentication or cryptographic proof of normalization. Conversion evidence lives outside source control. Production source pack from P300-C contains BER and DE_BILT only; HCMC V2 grammar can parse supported solar events but no new source fetched; V1 remains available for its existing known exercise. No internet retrieval from evaluator. Use permitted source terms and attribution, no private labels.

Sources: MeteoSwiss SwissMetNet BER / Zollikofen (official historical archive, attribution required, 30-day retrospective lag proxy); KNMI De Bilt 260 (official historical data, attribution, 14-day retrospective lag proxy, RH trace -1 treated unknown); current archived values may differ from historic availability or revisions. Different government source agencies, weather process similarities not independent predictive proof. MeteoSwiss precipitation aggregates begin at 06 UTC and end next day 06 UTC per official [timestamp convention](https://opendatadocs.meteoswiss.ch/general/download); V2 explicitly refuses BER precipitation calendar-day questions, does not relabel or shift the old terminal test. KNMI station daily values are 00–24 UT per [official documentation](https://www.knmi.nl/kennis-en-datacentrum/achtergrond/daggegevens-van-het-weer).

## Reproduce

```powershell
python -m ape.probability_question_v2 --question "Xác suất nhiệt độ trung bình Bern UTC ngày mai vượt 8 °C, tại 2023-12-01?" --data-dir PATH_TO_PACK --job-dir PATH_TO_NEW_LOCAL_JOBS --out answer.json
python -m ape.probability_question_v2 --question "Xác suất nhiệt độ trung bình Bern UTC ngày mai vượt 8 °C, tại 2023-12-01?" --data-dir PATH_TO_PACK --job-dir PATH_TO_NEW_LOCAL_JOBS --out readback.json --read-only
python -m unittest discover -s tests -p test_probability_question_v2.py -v
```

Only the explicit CLI or local Console action starts one bounded local Supervisor job; no account/network/external effects. The user answer explicitly names as-of, source, model, n, paired validation, uncertainty, and limitations; JSON preserves event, source, job/checkpoint/receipt and reason. Do not present as actual current probability. Independent question benchmark reports parse semantics separately from actual evidence answer; no synthetic fixture promoted.


A first independent 100-question test on the preceding frozen code was adverse; author did not access its questions or keys. The language revision only broadens explicit aliases and bounded grammar and corrects unsupported compound handling; no change to raw data, estimator, Supervisor, scoring, model, or prior receipts. A fresh independently frozen corpus is required for the revised semantic claim. Do not use old held test cases for promotion.

The original v1 normalized KNMI pack transposed TX and TN when positional input columns TG,TN,TX were assigned to mean,max,min. It is retired and must never feed a new job; all old ledgers remain immutable. V2 pack reconstructs both sources from the exact original raw bytes using explicit header naming, preserves trace UNKNOWN, checks source invariant min<=mean<=max for all known pairs per row, and records both origin and corrected hashes. The evaluator rejects v1 and inconsistent temperature rows even for rain/mean queries. Existing answers to old extrema jobs are invalid and must not be presented as evidence. Safe semantics guards explicitly implement no-day daily count as zero; unrecognized residual conjunctions/conditions, subday timing, backwards temporal direction, unsupported unit suffixes and ambiguous residual negation abstain or reject rather than drop terms. No prior blind corpus replay or numeric model change.

The executable grammar uses conservative complete lexical consumption: the question intent, one place/variable, UTC, date and horizon or explicit target range, aggregate/count, and the complete threshold/unit span must be recognized; remaining tokens must be explicitly inert connective or punctuation only. Unknown modifiers, extra numbers/comparisons/units, contradictory quantifiers, residual wind/humidity/other conditions, and textual count markers that are not completely recognized produce CLARIFY or ABSTAIN before a job. Some natural language formulations are intentionally unsupported. PARSED is not a generic natural language claim, and structured unsupported compound/quantile results never become READY.

## P330 REAL16 bounded grammar repair

Explicit next-day reference relations (including day after a specified origin), closed threshold/date ranges and fixed "within N weeks" (7*N days, within existing 31-day cap) are supported. Calendar-month/week expressions without a concrete daily window still ask for dates. Explicit closed range endpoints are included; open or mixed boundary qualifiers not supported remain refusals. Daily rain depth per day (mm/day or cm/day) means one daily accumulation, and is accepted only for daily comparisons/count/consecutive runs, never for a period-total sum or a different rate/denominator. No source-day override, rate conversion, new source or arbitrary logical complement. Exact count/threshold contradictions and residual text remain refused. No model, label window, source registry, scorer, job or prospective policy changes.

A bare "from DATE"/"tinh tu DATE"/"ke tu DATE" cannot determine whether DATE is an origin or the first included target day. It now asks for the distinction, except an explicit next-day relation; use a named origin or a concrete inclusive target range plus independent origin. Numeric nonfinite values and overflow after unit conversion are invalid rather than exceptions or executable thresholds.


## P360 REAL24 preview and clarification (opt-in)
`preview_question(question)` performs pure parsing, returns the complete recognized event,
inclusive first/last target date and exclusive interval end for PARSED, and a field-specific clarification for CLARIFY. No source read, probability or job.
The `preview_id` binds the original text and resulting interpretation; it is a deterministic integrity check, not a signature or independent proof of user intent.
The caller must invalidate its current preview on any text edit and display the new preview before confirming.

`clarify_question(preview, choice_id="origin")` or `clarify_question(preview,revised_question=full_text)` verifies the exact previous preview and reparses the complete corrected text. No implicit carryover or hidden field inference. For a single unqualified "from DATE", choices bind origin DATE or first included target DATE (origin DATE-1). Other semantic tokens remain, and existing execution certificate is applied. Temperature-statistic and UTC choices likewise preserve all other input; unsupported/multiple fields require a complete explicit restatement. A choice may still require further clarification or abstain. The same question/choice deterministically produces the same preview.

`validate_preview(preview)` checks the whole preview against fresh parsing. `confirm_question(preview, data_dir, job_dir, run=True)` verifies and delegates to the unchanged shared baseline `ask`, including data/semantic/receipt checks; `run=False` is read-only. An honest nonparsed preview returns refusal, never a job. Old direct ask remains compatible. A parsed preview is not readiness; availability and sufficient history remain independently checked.

The CLI preserves the old direct mode and adds explicit `--question ... --preview-only --out preview.json`, `--preview-in preview.json --clarify-choice first_target --out clarified.json` (or `--revised-question FULL_TEXT`), and `--preview-in clarified.json --confirm-preview --data-dir PACK --job-dir JOBS --out result.json`. No effect unless the last confirmation reaches existing semantic and source admission.

## P390 REAL29: bounded dialogue state

`begin_dialogue(question)` and `dialogue_turn(state, reply)` support finite explicit short answers:
UTC, temperature statistic, ambiguous date role, missing exact date/place/horizon,
aggregation and threshold; corrections written as "doi/sua nguong/ngay goc/dia
diem/bien thanh VALUE" preserve other tokens and are reparsed. Full explicit
new intent starts a fresh field-provenance chain. Bare negation/cancellation
removes confirmation authority; further short fragments cannot revive cancelled
intent. Unresolved reply blocks confirmation, rather than falling back to a prior
parsed event. A short answer can still produce CLARIFY or ABSTAIN. Compound,
unsupported or contradictory semantics never become ready by stripping tokens.

State contains initial text, bounded reply history, exact preview,
field_provenance (value, source turn, type and most recent validation turn),
status, reason, and current confirmation ID. Field provenance identifies text
turns, not independent source authentication; derived values rely on the finite
parser and combined question. `validate_dialogue` replays bounded dialogue state
and compares the entire canonical object. `confirm_dialogue(state,
confirmation_id, data_dir, job_dir, run=...)` verifies the current ID and READY_TO_CONFIRM,
then reuses the baseline evaluator and all source guards. Caller must retain latest
state; a stateless old state is not a revocation database. No default change,
provider, LLM, job or probability from the dialogue layer.

CLI: \`--question FULL_TEXT --dialogue-start --out state.json\`; \`--dialogue-in state.json --reply SHORT_TEXT --out next.json\`; \`--dialogue-in next.json --confirm-dialogue EXACT_CURRENT_ID --data-dir PACK --job-dir JOBS --out result.json\`. Explicit full restatement is required after an unresolved reply, so subsequent partial correction cannot revive an ambiguous old intent.

Follow-up: UTC and a truly missing explicit origin can be answered in either order; per-field source turn records the answer actually provided, not the currently requested field. Exact punctuation-tolerant cancellation phrases remain terminal until explicit new intent. An unsupported locality may be corrected only with an explicit place replacement on a fully certified prior event; residual qualifiers, unsupported other corrections and implicit substitutions still block.

## P420 REAL36: conservative natural short replies and cancellation

The finite dialogue grammar recognizes neutral polite wrappers ("vui long",
"nhe"), explicit field changes ("sua nguong sang ...", "doi sang LOCATION",
"ngay goc chuyen sang DATE", "doi thoi han sang N ngay") and explicit short
missing-value answers ("tai LOCATION", "moc la DATE", "theo UTC"). Exact
cancellation phrases and cancel-first clauses block confirmation even when a
following clause asks another question. Accented affirmation "đúng" is not
" dừng "; ambiguous accentless "dung" is not interpreted as either confirmation
or cancellation. No short affirmative is a confirmation token.

A change reparses the entire statement and checks nonchanged semantic fields.
Field provenance records the explicitly supplied field and preserves untouched
comparison/units when unchanged. Residual conditions, unknown corrections,
ambiguity and unsupported contexts remain NOT_READY. Stale confirmation is
rejected against the latest state; no default/source estimator change.

### Explicit grid grammar (query adapter integration separate)

The only new ICT event template is an explicitly named ERA5 **grid cell**
10.75,106.75 near TP.HCM, Sunday as retrospective origin, following Mon–Sun ICT
week, at least three days each with at least 1 mm rain. Example:
`Xac suat o luoi ERA5 10.75,106.75 TP.HCM ICT co it nhat 3 ngay luong mua tu 1 mm tro len trong 7 ngay tiep theo tu thu Hai den Chu Nhat, ngay goc 2019-05-05?`
Origin window 2019-01-01 through Sunday 2023-12-24, Sunday only.
The preview interval end is ISO +07:00. This is semantic preview, not a
source-ready receipt or a claim about a station/all-city weather.
Other grid cells, station terms, local-day mismatches, changed thresholds or
horizons, current dates and residual qualifiers do not fall through to UTC
weather semantics. Actual data pack and mature-history admission remain the
responsibility of the existing downstream evaluator.

## Opt-in untrusted semantic intent review (development)
`--model-intent-review-in ENVELOPE.json --out NEW.json` accepts exactly `utterance`, `proposal` (`operation` SET/CANCEL/CLARIFY, `canonical_question` string), and `prior_dialogue` (null or validated active dialogue). It does not invoke a provider, access source data, accept job parameters or produce p. It reparses canonical SET syntax, presents prior-state hash, proposed event/window and per-field differences; even valid syntax is explicitly `PROPOSAL_REVIEW` with semantic grounding unverified, not READY or an active preview. Model-only cancellation is `CANCEL_REVIEW`, not state mutation. A cancelled prior cannot be resurrected. Human must restate/accept an exact canonical question through the existing deterministic preview/confirmation path; no automatic route to jobs. The P540 shadow validator and existing CLI/default unchanged. No fresh semantic quality claim from a structural test; no model provider is configured by this mode.
