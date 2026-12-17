# APE-04-R6 — External timestamp candidate pilot (synthetic canary only)

**No external request was made during R6 engineering.** G04 remains
`CONDITIONAL_EXTERNAL_CUSTODY_UNVERIFIED`; G05 remains blocked. This is a
bounded, manual, public-provider feasibility pilot. It uses a randomly generated
32-byte canary unrelated to forecasts, files, outcomes or user data. It does not
run any prediction, qualify a provider, establish independent custody, or
provide an operational external timestamp gate.

## Candidate provider and evidence

Provider-published sources reviewed 17 December 2026:

- FreeTSA service/usage policy (updated 16 December 2026):
  https://freetsa.org/freetsa.html
- Certification Practice Statement: https://www.freetsa.org/freetsa_cps.html
- Official request instructions: https://freetsa.org/index_en.php
- RFC 3161: https://www.rfc-editor.org/info/rfc3161/
- OpenSSL 3.x TS/CMS/verify documentation:
  https://docs.openssl.org/3.5/man1/openssl-ts/
  https://docs.openssl.org/3.5/man1/openssl-cms/
  https://docs.openssl.org/3.5/man1/openssl-verify/

FreeTSA publicly permits one timestamp request per second per IP and commercial
use, without requiring a separate commercial licence. The service is best effort,
without SLA, non-qualified and not independently audited. The provider declares
signed accuracy of ±500 ms and millisecond timestamps with additional truncation
error less than 1 ms (new format since 14 December 2026). The default timestamp
policy is 1.2.3.4.1; these OIDs are OpenSSL defaults, not registered policy
identifiers. The service states that IP addresses may be logged for abuse
control but timestamped hashes are not retained. These are provider statements,
not independent findings. We do not select a paid service, install anything,
set up an account, use Tor, or approve operational trust in this pilot.

The fixed profile uses exact byte and DER SHA-256 pins published in the two
provider documents:

| Artifact | Exact distributed PEM bytes SHA-256 | DER SHA-256 |
|---|---|---|
| root | 2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438 | a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc |
| signer | 8bfb0305bb64e2571ca507552ef3245cb1c2fee8728e0ff8689225081ea13467 | 32e841a95cc1164101ffde41298ef2fc75c1c4372ef095e88a6bbd47dfb191fc |

The provider states its signer uses ECDSA P-384 and that recent tokens include
ESSCertIDv2 SHA-256. The pilot verifies via OpenSSL, without downloading or
trusting arbitrary CAs, and does not independently attest provider key handling,
token issuance logs or time sources. Pins cannot be supplied through CLI.
Downloaded artifacts must match exactly; any mismatch, rotation, format
incompatibility or unavailable service is a blocked experiment requiring review,
not a reason to loosen checks or change providers automatically.

## Offline implementation and tests

`prepare` creates an exclusive directory containing manifest.json and
request.tsq. The strict canary manifest uses a random 256-bit value, a locally
declared UTC issue time and a fixed 30-minute expiry. The RFC 3161 request
commits to canonical JSON by SHA-256, requires a nonce and requests certificate
inclusion, with the fixed provider policy. It accepts no caller files and performs
no networking. A failed attempt is never auto-deleted or overwritten.

`verify` independently recomputes the commitment and validates original request
and response, explicit pinned root & signer (both file/DER hashes), chain at
current time and signed genTime, SHA-256, policy and nonce, then separately checks
the extracted CMS token using the pinned signer only (no embedded-certificate
lookup), blocking a different signer from the same trusted CA. It requires the
signed 500 ms accuracy plus a 1 ms truncation allowance and fixed 1 s local clock
uncertainty margin; the whole interval must be strictly after issue and before
expiry, with no timestamp from the future beyond margin at verification.
The local clock allowance is a conservative pilot assumption, not an
independently measured bound. A clock mismatch, missing accuracy or unexpected
policy/resolution rejects.

An optional root_ca.crl, if present, is verified by OpenSSL against the pinned
issuer for the pinned signer at current time and genTime. The CRL is rejected on
invalid signature, dates, coverage or revocation. A CRL check does not establish
fresh OCSP, historical long-term trust or independent revocation evidence: the
provider explicitly says its CRL is issued infrequently with one-year validity
and recommends OCSP. Results always report `ocsp_verified: false`,
`revocation_verified: false`, `external_trust_verified: false` and the
unchanged G04 gate; a successful CRL check only sets
`crl_signature_coverage_checked: true`. No online OCSP call is made in R6.
If the CRL is missing, no CRL evidence is asserted. A CRL first issued after
genTime can cause historical validation to reject, rather than silently weakens
the time check.

OpenSSL 3.x is required, using bounded input/process output, no shell and a
controlled environment. All source files and input artifacts remain local; no
raw canary, request, certificate or response is uploaded by the Python code.
Trust in the local OpenSSL installation and host is assumed. Existing R5 and
forecast modules are unchanged.

Reproduce laboratory checks with local ephemeral CA/EC P-384 TSA certificates
and a separately created signed CRL. No provider calls occur:

```text
openssl version
python -m unittest discover -s tests -p test_external_timestamp_pilot.py -v
```

These cover real locally signed timestamp tokens, wrong root/signer pins,
alternate signer under same pinned CA (TS check independently passes but CMS
pin check rejects), nonce replay, modified commitment, malformed/trailing data,
signed accuracy/time mismatch, non-revoked, revoked and malformed CRL, absent
OpenSSL, strict manifests and exclusive directories. All test credentials
are ephemeral and never committed. Missing OpenSSL skips only crypto fixtures
and is not cryptographic evidence.

## One manual external trial on the laptop

Only when the reviewed R6 code is present locally in APE, the operator chooses
to make a public, synthetic-only request. No AI Commerce changes. From the
APE checkout root in PowerShell, verify `git rev-parse HEAD` matches the reviewed
R6 source and check `openssl version` (3.x). If OpenSSL is not on PATH and an
existing Git for Windows distribution contains the OpenSSL program at
`C:\Program Files\Git\usr\bin\openssl.exe`, an optional session-only change is
`$env:Path = "C:\Program Files\Git\usr\bin;$env:Path"`.
Do not install anything or alter permanent PATH; stop if OpenSSL is unavailable.

Perform exactly one outgoing POST and fixed public certificate/CRL GETs. There
are no redirects, retries, alternative endpoints, or real/proprietary data.
Use exact byte output with curl.exe -o, not PowerShell text redirection:

```powershell
& {
    $ErrorActionPreference = 'Stop'
    openssl version
    if ($LASTEXITCODE -ne 0) { throw 'OpenSSL unavailable; stop' }
    $attempt = Join-Path $env:LOCALAPPDATA ('APE-R6-' + [guid]::NewGuid().ToString('N'))
    python -m tools.external_timestamp_pilot prepare --directory $attempt
    if ($LASTEXITCODE -ne 0) { throw 'Prepare rejected; preserve attempt' }
    function Get-PublicEvidence($url, $name) {
        $code = & curl.exe -q --fail --silent --show-error --proto '=https' --connect-timeout 10 --max-time 30 --max-filesize 2097152 --retry 0 --max-redirs 0 -o (Join-Path $attempt $name) --write-out '%{http_code}' $url
        if ($LASTEXITCODE -ne 0 -or $code -ne '200') { throw "GET failed; preserve attempt" }
    }
    Get-PublicEvidence 'https://freetsa.org/files/cacert.pem' 'cacert.pem'
    Get-PublicEvidence 'https://freetsa.org/files/tsa.crt' 'tsa.crt'
    Get-PublicEvidence 'https://www.freetsa.org/crl/root_ca.crl' 'root_ca.crl'
    if ((Get-FileHash (Join-Path $attempt 'cacert.pem') -Algorithm SHA256).Hash -ne '2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438') { throw 'Root pin mismatch; stop' }
    if ((Get-FileHash (Join-Path $attempt 'tsa.crt') -Algorithm SHA256).Hash -ne '8bfb0305bb64e2571ca507552ef3245cb1c2fee8728e0ff8689225081ea13467') { throw 'Signer pin mismatch; stop' }
    Start-Sleep -Seconds 3
    $query = Join-Path $attempt 'request.tsq'
    $code = & curl.exe -q --fail --silent --show-error --proto '=https' --connect-timeout 10 --max-time 30 --max-filesize 2097152 --retry 0 --max-redirs 0 -H 'Content-Type: application/timestamp-query' --data-binary "@$query" -o (Join-Path $attempt 'response.tsr') --write-out '%{http_code}' 'https://freetsa.org/tsr'
    if ($LASTEXITCODE -ne 0 -or $code -ne '200') { throw 'POST failed; preserve attempt; no retry' }
    $report = python -m tools.external_timestamp_pilot verify --directory $attempt
    if ($LASTEXITCODE -ne 0) { throw 'Verification rejected; preserve attempt; no retry' }
    $report | Set-Content -LiteralPath (Join-Path $attempt 'verification.json') -Encoding utf8
    $report
}
```

The CRL is retrieved before the POST so it may cover genTime; no bypass if any
network/domain is unavailable, if local clock is wrong, or if a policy changes.
Do not repeat a rejected attempt automatically. Preserve the whole directory
outside all public repos, including partial/rejected artifacts and console
failure details. Report verification.json (hashes and status only) or the
failure reason to Brain; keep raw files privately available for independent
retention/verification. A public candidate signature/CRL check is still only
technical evidence, not a G04 pass or validated forecasting capability.
Independent provider archival, fresh authenticated OCSP/historical revocation
and independent custody remain follow-up requirements; no contract change or
scientific promotion is implied.
