# APE-04-R8 — Validator enrollment preflight

Work packet APE-G04-ATV-20261220-01 in issue #13. Existing R3 is a synthetic custody rehearsal, not enrollment. No device has been enrolled by this runbook. Follow the unchanged G04 acceptance in issue #4; do not use real labels.

## 1. Owner-side readiness, read-only

1. Name the roles: Research submits a frozen candidate, the Validator approves and runs the evaluator, and an independently controlled verifier/registry decides which evidence and release to accept. Record which role can change app, keys, policy, ledger, storage, account recovery and backup. If Research can control any of those Validator or verifier functions, stop the affected lane. A separate phone or chat is not independent authority by itself.
2. On the existing Android, privately read the model, Android/ROM build and security patch in Settings. Record only a capability summary publicly. Do not enable USB/wireless debugging, change bootloader/backup settings, enable sharing, export keys, or publish serial numbers or raw identity data. No supported access path or approved evaluator: report BLOCKED, not unsupported hardware.
3. Obtain the audited evaluator build and pin its exact artifact digest, package, version and signing identity through a source independent of Research. Verify installation and update authority. Separately inspect cloud backup, device-to-device transfer, account recovery, removable storage and administrative access. An app manifest flag alone does not establish device-to-device exclusion.

## 2. Future authorized synthetic enrollment

The independent verifier freezes policy, trusted roots, revocation sources and expected app/boot claims before the ceremony. Do not assume a Google chain on a particular ROM. Create one fresh nonsecret challenge. Verify certificate chain and revocation off-device with approved platform/library primitives, app signing identity and version, challenge, key binding and proof of possession, documented key security level, and both locked bootloader and verified boot. Record hardware-backed claims only when the returned evidence and approved policy support them. Verify the evaluator's actual build/installation separately; package attestation alone is not an exact executable measurement.

A fresh signature from an enrolled key proves fresh possession under the verified key, not fresh boot or evaluator state. When policy requires a current device state, require an independently verified fresh attestation with the current challenge and a documented binding to the enrolled authority. A reissued or unrelated credential cannot stand in for that binding.

Before recording successful enrollment, verify that the actual independent role controls use of the key, custody and the external decision/continuity registry. A successful technical check does not resolve admin, backup or evaluator-control evidence. Preserve the private evidence and publish only status, opaque IDs and permitted reference digests.

## Stop / proceed

- Missing evaluator or approved trust path: BLOCKED. Root/version/nonce/boot mismatch: reject. Missing or unproven control: hold G04.
- R9/R10 synthetic checks may proceed without enrollment. Native attestation or release must not proceed from fixture results.
- The minimum owner-side preflight is to identify who actually controls the independent role and privately confirm the Android's software/capability information. Do not expose private device identities.

Sources: [Android verification](https://developer.android.com/privacy-and-security/security-key-attestation), [AOSP attestation fields](https://source.android.com/docs/security/features/keystore/attestation), [Android backup and device transfer](https://developer.android.com/identity/data/autobackup), [RFC 9334](https://www.rfc-editor.org/rfc/rfc9334).
