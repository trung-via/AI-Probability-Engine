# APE-04-R9 — Remote-attestation protocol fixture

**Fixture only.** Until R8 independently enrolls an actual verifier and an
approved validator identity, runtime remains `HOLD_R8_ENROLLMENT_REQUIRED`.
No signed attestation receipt, Android device check, trust-anchor verification,
backup isolation, validator custody, or G04/G05 promotion is implied. No live
enrollment, network, raw attestation import or deployment entry point is present.

Run the isolated rehearsal in the test suite:

```text
python -m unittest discover -s tests -p test_attestation_verifier.py -v
```

The synthetic ledger uses the existing custody module's private-path convention
and the same stdlib SQLite `BEGIN IMMEDIATE` transaction pattern. It uses its own
disposable database; never point it at a real custody or release ledger. It issues
a fresh 128-bit nonce and a bounded verifier-clock window. A canonical, size-capped,
synthetic-only request binds ceremony, protocol, policy, source, validator build,
config and enrolled-key placeholders. Any fixture decision is written atomically,
while an exact retry returns the same non-authorizing record, including after
expiry; a conflicting retry is rejected. Transient modeled verifier unavailability
consumes no decision. An independently changed verifier policy stops any old-policy
request, including readback through this API. No private IDs or nonce are emitted
in a consume record.

The fixed fixture profiles model appraisal outcomes; they are not X.509 tests.
This component does not parse certificates or prove key possession, independent
policy control or rollback protection. In real deployment a separate verifier must
apply independently approved trust roots, revocation and reference values to signed
fresh evidence, verify exact key and frozen scope, protect policy and registry from
Research, and issue a signed result. Bound freshness to the verifier's trusted
clock; a fresh signed nonce does not make every attested claim fresh. A local replay
fixture cannot authorize the R10 release path. Apply
[RFC 9334](https://www.rfc-editor.org/rfc/rfc9334.html), especially Sections 8 and 10,
to the future runtime design, and verify the actual device/app/backup boundary
separately.
