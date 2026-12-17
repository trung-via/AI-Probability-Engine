# APE-04-R4 — Prospective validation preflight (synthetic only)

**Technical preflight, not a live or independent prospective experiment.** G04 remains
`CONDITIONAL_EXTERNAL_CUSTODY_UNVERIFIED`; G05 is blocked. R4 does not substitute
for R2/R3 blind holdout custody or modify ACCEPTANCE. It develops the prerequisite
for eventually evaluating genuinely future public outcomes that do not yet exist.
No account changes, remote calls, real event labels, real forecasts, secrets, or
AI Commerce changes. This module is not the G10 append-only ledger: it does not
enforce one release, persist attempts, stop new commitments, verify provenance,
authenticate external receipts, or prevent a caller from changing outcome records.

## Synthetic contract and commands

All inputs must specify `version: "ape-g04-r4-synthetic"` and `synthetic_only: true`.
Every object rejects extra/missing fields; dates must use canonical UTC seconds
(`YYYY-MM-DDTHH:MM:SSZ`); digests are lowercase hexadecimal SHA-256 strings (64
characters). Values are declarative checks, not independently verified hashes
of data/model/config/provenance. Synthetic input only, stored locally outside
the repository. The synthetic flag is a caller assertion, not proof of synthetic
origin; do not process actual labels or publish their unsalted commitments
(low-entropy labels can be guessed). JSON duplicate keys/nonfinite numbers are rejected; CLI limits
each input to 16 MiB.

- **Manifest:** version, synthetic_only, batch_id, cutoff, issued_at, epsilon
  (log-loss clipping), protocol_digest, candidate_digest, baseline_digest,
  code_digest, config_digest, feature_source_digest, outcome_source_digest,
  rows. Each row: target_id, target_start, target_end, candidate_p, baseline_p.
  Require cutoff <= issue < target start < target end, unique IDs, 20–10,000
  targets and finite probabilities [0,1]. Binary targets are predefined by the
  protocol hash, not generated or interpreted by this tool. No label fields.
  Normalize signed zero and representable numeric probabilities, sort rows by
  target ID, hash normalized manifest with canonical JSON. This is a semantic
  commitment, not a hash of raw file bytes. Output: manifest and commitment.
- **Mock receipt:** version, synthetic_only, repository
  (`trung-via/AI-Probability-Engine`), commit_sha (40 lowercase hex), run_id
  (positive integer), event (`push`), observed_at, commitment. Caller passes
  expected SHA and run ID separately for binding checks; both are untrusted
  until independently obtained. Require issue < observed_at < earliest target
  start, recompute manifest commitment and match it and the exact expected
  commit/run. A locally supplied time within that interval cannot establish
  authenticity; a hand-crafted receipt can pass shape checks, and success
  always emits `UNVERIFIED_EXTERNAL_RECEIPT`. A missing, stale, malformed or
  contradictory receipt rejects. No clock or API calls are made.
- **Synthetic outcomes:** version, synthetic_only, commitment, reconciled_at,
  rows. Each row: target_id, label (integer 0/1), available_at, source_digest
  (matches frozen outcome_source_digest), evidence_digest. Require each and
  every frozen ID exactly once, target_end <= available_at <= reconciled_at
  and reconciliation strictly after the latest target_end. The tool verifies
  only shape, chronology and digest binding, not actual timestamps, event
  existence or evidence contents. Compute Brier and clipped natural-log loss
  for candidate and baseline for the complete paired cohort, aggregate-only.
  Output is `SYNTHETIC_RECONCILIATION_PASS` with
  `receipt_status: UNVERIFIED_EXTERNAL_RECEIPT`, the unchanged conditional
  gate, commitment, receipt and outcome digests. Identical inputs give the
  same result; the tool does not persist, enforce release uniqueness or
  authorize evaluation. Different synthetic outcomes could be supplied on
  subsequent calls; real confirmatory repeated scoring is not authorized.

CLI from repository root, using synthetic JSON prepared according to the
contract above. Replace SHA and run ID with the same **mock** values as the
receipt. Use PowerShell output redirection with UTF-8 on Windows.

```text
python -m tools.prospective_ceremony freeze --manifest mock_manifest.json
python -m tools.prospective_ceremony check-receipt --frozen mock_frozen.json --receipt mock_receipt.json --expected-commit-sha MOCK_40_HEX_SHA --expected-run-id 12345
python -m tools.prospective_ceremony reconcile --frozen mock_frozen.json --receipt mock_receipt.json --outcomes mock_outcomes.json --expected-commit-sha MOCK_40_HEX_SHA --expected-run-id 12345
python -m unittest discover -s tests -p test_prospective_ceremony.py -v
```

Save successful freeze JSON output as mock_frozen.json. CLI exit 0 means only
synthetic contract/preflight success. Exit 2 means rejected. The test fixture
uses invented dates and outcomes; it is NOT an actual prospective observation,
a power calculation, or evidence of predictive skill.

## Proposed operational protocol (not implemented or authorized for real data)

1. Before any real target, independently approve a falsifiable protocol:
   exact event/source definitions and revisions; point-in-time feature cutoff
   and availability; dataset rights; population/window and candidate/baseline
   models; MDE, alpha/family correction, power >=0.80, paired dependence-aware
   interval and calibration plan, clipping; trial/attempt budget and unique
   cohort schedule. Predefine handling of unavailable/canceled events, source
   corrections and missing predictions. Track every planned cohort, attempted
   commitment (including incomplete, rejected, abandoned and failed attempts)
   and outcome/reconciliation; never choose surviving winners after outcomes.
   Twenty rows is only a preflight shape floor, not statistical adequacy.
2. Generate a complete frozen manifest or commitment in a designated public
   snapshot of permissible synthetic/public information; do not publish
   proprietary inputs, personal data or hidden labels. Pin exact source blobs,
   model/config, candidate hashes and immutable source commit. Git author and
   committer dates and local system clocks can be set by the author; they are
   not prospective timestamps. One must bind the receipt to the exact bytes
   or independently recomputed semantic commitment, not merely to a branch
   name or claimed hash.
3. Proposed GitHub option: separately retrieve provider-authenticated push
   workflow run ID, repository, event, full exact head SHA, and service-origin
   creation timestamp before earliest target start (strictly after issue);
   validate the pinned workflow version and scope and fetch the exact commit
   snapshot. The run must independently bind that snapshot to receipt time.
   The verifier must authenticate the metadata via approved connector/API
   rather than relying on caller JSON, workflow log text, commit dates or a
   pasted screenshot. Record the retrieval provenance and provider identity,
   run metadata and source blobs in independent retained receipts/archive;
   account for deletion, history rewrites, reruns and provider clock
   uncertainty. Mere CI success is not proof of time or independence.
   Current project connector observations omit the required service timestamp
   and full head SHA in workflow run/job summaries; connector availability
   and authenticated receipt procedure remain blockers, not implemented.
   Full API reference: https://docs.github.com/en/rest/actions/workflow-runs
4. Alternative future option: a trusted RFC 3161 timestamp authority (TSA)
   returns a signed token binding a message imprint and genTime. An
   independent verifier must validate the exact imprint, signed token,
   policy, nonce where used, trusted certificate chain/revocation and time
   uncertainty, and preserve verifiable evidence. No TSA selected, contacted
   or trusted here; no new dependency. RFC: https://www.rfc-editor.org/info/rfc3161/
5. Only after targets end and outcomes become available, an independent
   evaluator obtains authoritative outcome evidence from preregistered
   sources; validates timestamps, availability and revisions; verifies
   feature provenance and candidate freeze; inventories all attempts,
   reconciles the complete cohort once, and releases aggregate scores with
   preregistered uncertainty and decision. Missing or unverified evidence
   remains blocked/insufficient. A trusted timestamp alone cannot prove
   independent evaluation, feature availability, or non-selection of attempts.
   Public future outcomes may avoid early access to nonexistent labels but
   do not establish independent blind-set custody or genuine validator
   identity. Preserve current G04 gate criteria; Brain cannot promote itself.

## Coverage and status

Local synthetic tests exercise canonicalization, no outcomes in freeze,
invalid identifiers/digests/NaN/booleans, duplicate and missing targets,
timestamp boundary/backdating/late/wrong-source checks, binding to commit/run
and changed manifest, outcome source and time checks, complete paired
reconciliation, deterministic retry computation and strict JSON CLI behavior.
No external receipt is authenticated, no persistent release audit is created,
and no live trial/prediction is launched.
