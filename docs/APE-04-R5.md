# APE-04-R5 — RFC 3161 offline laboratory timestamp rehearsal

**Technical rehearsal only.** G04 remains
`CONDITIONAL_EXTERNAL_CUSTODY_UNVERIFIED`; G05 is blocked. R5 proves that a
synthetic forecast commitment can be submitted to the standard RFC 3161
request/response protocol, and that a locally generated TSA signature,
certificate path, request binding and claimed timestamp can be validated.
The ephemeral laboratory signer and CA are under the test operator's control.
They can sign fabricated times. A successful check is **not independent
external timestamp evidence**, scientific validation, access isolation,
data provenance, durable release or prospective predictive skill.

## Design

- Preserve existing R4 tools, mock receipt statuses, canonical SHA-256
  semantic commitment and runtime fingerprint. No scoring, predictions, live
  data, hidden outcomes, network request, account change or AI Commerce work.
- Use OpenSSL 3.x `ts` rather than hand-written cryptography or ASN.1.
  The local rehearsal was tested with OpenSSL 3.5.10. The implementation
  requires supported explicit trust options and the strict English `ts -text`
  format; unsupported versions/formats reject. There is no pip dependency,
  installer, service or Windows deployment. Tests of actual signing are
  skipped only when no OpenSSL executable is discoverable; that skip is
  **not** cryptographic evidence. A missing binary in the CLI rejects.
- `request` validates the complete synthetic R4 frozen manifest and recomputes
  its semantic commitment. It produces a DER request whose message imprint
  is the exact 32-byte commitment, SHA-256, freshly generated nonzero nonce,
  requested signer certificate and laboratory-only OID
  `1.3.6.1.4.1.32473.1` (RFC 5612 documentation example enterprise number;
  not an APE-registered or trusted provider policy). No request upload.
- `verify` repeats frozen-manifest validation and accepts the exact DER request,
  DER response, one PEM laboratory trust anchor and separately supplied
  SHA-256 pin of the **exact PEM bytes**, including line endings. All three
  inputs are snapshotted into a private temporary directory before the checks.
  The caller provides the pin; the software does not prove its independent
  origin. No operating-system trust store fallback is requested: OpenSSL
  receives explicit root `-CAfile`, fresh empty `-CApath` and empty
  `-CAstore` directory (native path on Windows, URI on POSIX), plus a controlled empty config and environment
  without inherited OpenSSL, SSL trust or proxy overrides. The local binary,
  its installation/modules and host integrity remain a trust assumption.
  The test actually rejects the wrong root even if environment variables
  point to the genuine laboratory root.
- OpenSSL performs canonical DER roundtrip checks (reject trailing or
  noncanonical bytes), certificate-path and signature validation, once with
  the original request (nonce, imprint and policy binding) and again with
  the exact recomputed frozen digest (reject a swapped query + matching
  response). Require SHA-256, expected policy, version 1 and nonzero nonce
  in both parsed request and signed response, and requested certificate
  inclusion. Reject any response other than Granted. A third query-bound
  chain verification at the signed genTime also checks certificate validity
  then, in addition to current-time validation. No revocation, historical
  trust, certificate-status evidence, TSA clock attestation or independent
  control has been established.
- Parse the signed genTime and accuracy only from the already verified
  response snapshot. Fail closed if accuracy is missing, zero, malformed
  or too large (>60 s); milliseconds and microseconds when present must
  be 1..999. Preserve fractional genTime. Require explicit operator-supplied
  synthetic clock-uncertainty allowance (1,000–60,000 ms) **added** to signed
  accuracy, and require the *whole* resulting time interval strictly after
  issue time and strictly before the earliest target start. The allowance
  is a lab assumption, not measured or guaranteed by a trusted service.
- Use bounded input reads (2 MiB per DER/root artifact; R4 manifest limit),
  bounded subprocess stdout readback (256 KiB), private temporary output
  capture, no shell invocation, 15-second timeout per OpenSSL operation.
  The request output uses exclusive create (never overwrites). The CLI returns
  generic rejection on errors, no key/path/outcome disclosure.
- Record commitment and raw request/response/root hashes, policy OID, genTime,
  accuracy, laboratory clock allowance and OpenSSL version in aggregate-only
  output. No output of private key or forecast rows. The result always has
  `external_trust_verified: false`, `revocation_verified: false`,
  `synthetic_only: true`, and the unchanged G04 gate.

## Reproduce offline (no external TSA)

From the repository root, using a local OpenSSL 3.x installation already
available on PATH:

```text
openssl version
python -m unittest discover -s tests -p test_timestamp_ceremony.py -v
```

The test fixture creates an ephemeral CA and an RSA TSA certificate with
critical timeStamping EKU, local signer key, explicit lab policy and signed
accuracy. It freezes synthetic batches around the local test time, creates
real DER requests, signs them locally and verifies the actual responses.
Keys, certificates, serial files and responses exist only in temporary
directories for the test. They must never be checked into the public repo.
Adversarial offline checks cover wrong digest even with an internally matched
query/response, same digest/different nonce, missing nonce, wrong hash policy,
wrong root/pin/ambient trust, malformed/trailing/tampered bytes, expired
signer, absent signed accuracy, early/late timestamps, margin crossing
target window, bad synthetic flag, OpenSSL absence and CLI overwrite
rejection. No real trial, provider request or outcome is initiated.

The CLI can also be run against separately prepared **synthetic laboratory**
artifacts (use an R4 frozen manifest, no real data):

```text
python -m tools.timestamp_ceremony request --frozen mock_frozen.json --output mock.tsq
python -m tools.timestamp_ceremony verify --frozen mock_frozen.json --request mock.tsq --response lab.tsr --root-pem lab-root.pem --expected-root-sha256 LAB_ROOT_PEM_SHA256 --clock-uncertainty-ms 1000
```

The request command creates the DER file and prints its hash, not a receipt.
For the verify command, the operator must provide a response from an offline
lab signer to that precise request, and obtain the root PEM pin separately
(e.g. SHA-256 of that lab-root.pem via a trusted test setup). The CLI never
creates a TSA or transfers hashes. Its output status
`SYNTHETIC_RFC3161_SIGNATURE_VERIFIED` is **lab-only**. Exit 0 means the
requested technical operation succeeded, exit 2 means rejected. Even a
valid response and apparently plausible genTime can be fabricated by a
local signer. A repeat of verification does not guarantee one-time release
or independent timestamp archival. The R4 mock receipt remains unverified.

## Operational blockers / next step

- RFC 3161: https://www.rfc-editor.org/info/rfc3161/
- OpenSSL ts command documentation:
  https://docs.openssl.org/3.5/man1/openssl-ts/
- RFC 5612 example-only enterprise number:
  https://www.rfc-editor.org/info/rfc5612
- Potential independent provider for future research only, **not selected,
  contacted, authorized or trusted in R5**:
  https://knowledge.digicert.com/general-information/rfc3161-compliant-time-stamp-authority-server

A production protocol would require advance approval of external provider
terms, policy OID and permitted message imprint use, source and rotation of
trust anchors and intermediate certificates, authenticated clock/accuracy
bounds, verified certificate chain and revocation evidence at the
appropriate time, independent retention/retrieval of original request and
immutable signed response, complete attempt inventory and independent
operator control. Do not send hidden labels, forecasts, proprietary inputs,
personal data or unsalted low-entropy commitments to providers. A separate
prototype must verify the provider under its actual declared policy before
any real evidence is accepted; the lab OID cannot qualify. Provider access
and Windows runtime have not been tested. Even externally authenticated
prospective timestamps do not establish independent blind holdout custody;
G04/G05 cannot be promoted by R5.
