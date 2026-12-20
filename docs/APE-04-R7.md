# APE-04-R7 — archived synthetic evidence intake

**Scope: technical intake only.** This command has no network operation, does
not generate or submit timestamp requests, and never changes R6, G04 or G05.
No retroactive certification. Use only a stable, private, local snapshot of
already archived R6 synthetic evidence, outside any public checkout. Do not run
against a shared, actively changed, user-supplied or network-mounted directory.

Run from the reviewed APE checkout with the same OpenSSL 3.x prerequisite as R6:

```text
python -m tools.historical_evidence_verifier --directory <private-local-snapshot>
```

Required files: original `manifest.json`, `request.tsq`, `response.tsr`,
`cacert.pem`, and `tsa.crt`. Optional files: `root_ca.crl`,
`ocsp_request.der`, `ocsp_response.der`, and `archive_receipt.bin`.
Use the original bytes, not regenerated files or text reconstructions. Only
these fixed file names are read. The report gives a digest and byte count per
file; it never prints artifacts or paths. Keep the full report private and
share only an approved, redacted result. No source file or evidence file is
written. The pinned R6 checker creates isolated temporary snapshots, then
removes them; its output is not a signed archive receipt.

The command evaluates the R6 signature/request/profile path with the original
SHA-256 imprint, nonce, policy, pinned signer and strict signed interval. If a
CRL exists it runs the same checks in R6; signature and coverage do not
establish independently attributed historical status for this case. R6 also
requires a chain and supplied CRL to validate at the current verification time;
a rejection for old evidence is not proof that it was invalid at the signed
time. The intake does not replace a historical validation policy.

- Exit **1**: R6 technical check succeeded and R7 decision is
  `HOLD_HISTORICAL_EVIDENCE`. Signature/request, status at genTime, and
  independent archive are separate report fields. The latter two are unverified.
- Exit **2**: technical intake rejected; no signature or trust verdict was
  obtained. Preserve original evidence and investigate privately; do not retry
  any external request.

The existing policy has no approved independent archive verifier or validated
historical OCSP import path. Optional bytes are inventoried, not assessed. A
current observation, file mtime, fabricated local receipt, or signed genTime
alone never promotes trust. The 17 December case remains on HOLD unless an
independent assessor can establish authenticated evidence applicable to the
original time and independently attributable preservation of that evidence.
Do not request a new timestamp or OCSP observation for the old case.

For a separately authorized prospective ceremony, record the original nonce/
CertID and bound request and signed response, the authorized responder chain,
status time bounds, revocation material, applicable policy and its version,
and raw artifact digests at acquisition. Retain the bundle together with an
independent authority's verified, attributable receipt binding the exact bytes
and preservation time. This is a future design requirement, not a verifier or a
permission to issue a request. Relevant specifications: [RFC 3161](https://www.rfc-editor.org/rfc/rfc3161), [RFC 6960](https://www.rfc-editor.org/rfc/rfc6960), and [OpenSSL 3 OCSP](https://docs.openssl.org/3.5/man1/openssl-ocsp/).
