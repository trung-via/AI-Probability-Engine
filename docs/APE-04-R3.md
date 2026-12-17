# APE-04-R3 — Synthetic custody ceremony (operator handoff)
Issue #4. Pinned base `88c275e5b6af2ce03be49da72f471c60d3fea9d0`; R2 local/CI/review completed in PR #6. This packet adds one tool and tests, preserving the R2 ledger and all runtime/scoring contracts. It reduces manual operation burden, not the scientific acceptance threshold.

## Same Windows laptop / same account (owner's chosen rehearsal)
Do not touch AI Commerce, its working tree, Chrome, scheduler, existing credentials, runner or account configuration. Use a separate APE checkout of the reviewed revision and a fresh directory outside both repositories, exclusively for the public synthetic fixture. No real labels, real ledger, network file shares, ACL changes or account creation. Choose an existing private storage location; Windows ACL checking is not implemented. These commands run from the APE checkout in PowerShell:

```powershell
git rev-parse HEAD
$state = Join-Path $HOME ('ape-synthetic-ceremony-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $state
$prepare = python -m tools.custody_ceremony --state-dir "$state" prepare | ConvertFrom-Json
$prepare | ConvertTo-Json -Depth 8
$id = $prepare.ceremony_id
python -m tools.custody_ceremony --state-dir "$state" probe --ceremony-id "$id"
# Expected with same account: BLOCKED_ACCESSIBLE, exit 2. Do NOT treat as passed isolation.
python -m tools.custody_ceremony --state-dir "$state" rehearse --ceremony-id "$id"
```

`prepare` writes only one uniquely named public, nonsecret marker. `probe` attempts ordinary directory enumeration and reads only the fixed-name marker, without outputting filenames or bytes; no ACL, bypass, escalation or real-label read. Missing path is UNAVAILABLE, never proof of denial. A genuine PermissionError on both checks is merely DENIAL_OBSERVED_NOT_ATTESTED. Read or listing success is BLOCKED_ACCESSIBLE. A fresh `rehearse` creates a dedicated synthetic SQLite ledger, registers a known 20-row public fixture, freezes constant predictions, releases rounded aggregate, retries the exact release from a second Python process and rejects changed freeze. It reports only aggregate and receipt commitments, observed git SHA/dirty status, tool hash, runtime fingerprint, reported OS identity, and one release count. It will not reopen the same rehearsal database; use a fresh ceremony when running again. Existing files/rejected attempts remain for private operator investigation. Local record digests are not signatures. The username is advisory; OS UID where available is only a local observation. Inspect/redact identity as appropriate before sharing JSON through an authorized channel; publish no paths or private files. Commands never declare scientific PASS.

## What must be done for G04 real access boundary
The same account has the same OS authority; process boundaries or separate folders are not independent custody. A synthetic PASS tests the ledger only, not G04. For independently controlled storage, the actual validator executes prepare/rehearse and actual Research executes probe against the same ceremony marker/path, with independently attributable evidence of distinct authority, verified source SHA (clean checkout), stable cohort identity and provenance, no Research read/admin/backup credentials or ability to modify the validator source, plus private audit and authoritative persistent release receipts. The marker is nonsecret; never test by attempting to read real labels. On separate machines, a nonexistent path is inconclusive: operator must separately demonstrate actual storage/account boundary exclusion. A human-controlled offline/removable store could reduce direct access if detached during Research, but sharing a Windows account does not prove independence, and attachment/administrative access, control of keys/backups and candidate integrity still require independent verification. No claim of security from path, local flags, reported identities or digests. Follow R2 runbook and disclosure rules; never treat coarse aggregates as confidentiality protection. G04 remains CONDITIONAL; G05 blocked until authenticated custody evidence accepted.

## Engineering evidence
Local Python 3.12 Linux: 81/81 unittest checks (76 inherited + 5 new), foundation and metadata demo PASS. Local same-principal probe reports BLOCKED_ACCESSIBLE; restart roundtrip returns one release event and rejects changed freeze. Permission-denial test is mocked and intentionally only DENIAL_OBSERVED_NOT_ATTESTED. Missing/mismatched marker, bad ID and repo path rejected or inconclusive. Rehearsal emits fixed public fixture Brier .25, no scientific edge. Runtime fingerprint remains the R2 value because only tools/tests/docs were added; historical metadata receipt unchanged. No Windows host execution nor real independent identity was performed.
