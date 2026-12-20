"""Synthetic R9 protocol tests; no network, devices, keys or actual appraisals."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from ape.core import canonical_json
from tools.attestation_verifier import FixtureRejection, SyntheticChallengeLedger


class R9FixtureTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "r9-fixture.sqlite"
        self.now = 1000
        self.scope = {
            "ceremony_id": "fixture-ceremony-a", "protocol_id": "fixture-protocol-a",
            "policy_digest": "1" * 64, "source_digest": "2" * 64,
            "build_digest": "3" * 64, "config_digest": "4" * 64, "key_digest": "5" * 64,
        }
        self.ledger = self.reopen()

    def reopen(self, policy=None):
        return SyntheticChallengeLedger(
            self.path, policy_digest=policy or self.scope["policy_digest"], clock=lambda: self.now
        )

    def submission(self, challenge, *, profile="fixture-valid", **fields):
        parsed = {key: challenge[key] for key in ("version", "challenge_id", "nonce", "scope")}
        parsed.update(profile=profile, **fields)
        return canonical_json(parsed).encode("ascii")

    def test_exact_retrieval_after_reopen_and_expiry_is_not_runtime_approval(self):
        challenge = self.ledger.issue(self.scope)
        self.assertRegex(challenge["nonce"], r"^[0-9a-f]{32}$")
        request = self.submission(challenge)
        first = self.ledger.consume(request)
        self.assertEqual(first["fixture_result"], "SYNTHETIC_PROTOCOL_VERIFIED")
        self.assertEqual(first["runtime_status"], "HOLD_R8_ENROLLMENT_REQUIRED")
        self.assertIs(first["authorization"], False)
        self.assertNotIn("nonce", first)
        self.now += 500
        self.assertEqual(self.reopen().consume(request), first)
        with self.assertRaisesRegex(FixtureRejection, "R9_CONFLICTING_REPLAY"):
            self.reopen().consume(self.submission(challenge, profile="fixture-revoked-key"))

    def test_expiry_future_and_rollback_before_issue(self):
        challenge = self.ledger.issue(self.scope, ttl_seconds=5)
        self.now -= 1
        with self.assertRaisesRegex(FixtureRejection, "R9_CHALLENGE_OUTSIDE_WINDOW"):
            self.ledger.consume(self.submission(challenge))
        self.now = challenge["expires_at"]
        with self.assertRaisesRegex(FixtureRejection, "R9_CHALLENGE_OUTSIDE_WINDOW"):
            self.ledger.consume(self.submission(challenge))

    def test_wrong_nonce_scope_key_and_active_policy(self):
        challenge = self.ledger.issue(self.scope)
        with self.assertRaisesRegex(FixtureRejection, "R9_BINDING_MISMATCH"):
            self.ledger.consume(self.submission(challenge, nonce="e" * 32))
        for field in ("ceremony_id", "protocol_id", "source_digest", "build_digest",
                      "config_digest", "key_digest"):
            with self.subTest(field=field):
                other = "fixture-other" if field.endswith("_id") else "b" * 64
                with self.assertRaisesRegex(FixtureRejection, "R9_BINDING_MISMATCH"):
                    self.ledger.consume(self.submission(challenge, scope={**self.scope, field: other}))
        with self.assertRaisesRegex(FixtureRejection, "R9_POLICY_MISMATCH"):
            self.reopen("a" * 64).consume(self.submission(challenge))
        with self.assertRaisesRegex(FixtureRejection, "R9_CHALLENGE_UNKNOWN"):
            self.ledger.consume(self.submission(challenge, challenge_id="a" * 32))

    def test_malformed_duplicate_larger_and_live_fields(self):
        raw = self.submission(self.ledger.issue(self.scope))
        for value in (b'', b' '*2049, b'[]', b'\xff', b' '+raw,
                      b'{"profile":"fixture-valid",'+raw[1:],
                      raw[:-1]+b',"attestation_chain":[]}',
                      raw.replace(b"ape-r9-synthetic-v1", b"runtime-v1")):
            with self.subTest(value=value[:40]):
                with self.assertRaisesRegex(FixtureRejection, "R9_REQUEST_INVALID"):
                    self.ledger.consume(value)

    def test_modeled_bad_root_and_revocation_remain_non_authorizing(self):
        for profile, reason in (("fixture-unknown-root", "SYNTHETIC_UNKNOWN_ROOT"),
                                ("fixture-revoked-key", "SYNTHETIC_REVOKED_KEY")):
            with self.subTest(profile=profile):
                raw = self.submission(self.ledger.issue(self.scope), profile=profile)
                receipt = self.ledger.consume(raw)
                self.assertEqual(receipt["fixture_result"], reason)
                self.assertIs(receipt["authorization"], False)
                self.assertEqual(self.reopen().consume(raw), receipt)

    def test_unavailable_does_not_consume(self):
        challenge = self.ledger.issue(self.scope)
        raw = self.submission(challenge, profile="fixture-verifier-unavailable")
        with self.assertRaisesRegex(FixtureRejection, "R9_SYNTHETIC_VERIFIER_UNAVAILABLE"):
            self.ledger.consume(raw)
        self.assertEqual(self.ledger.consume(self.submission(challenge))["fixture_result"],
                         "SYNTHETIC_PROTOCOL_VERIFIED")

    def test_parallel_conflicting_consumers_get_one_receipt(self):
        challenge = self.ledger.issue(self.scope)
        gate = Barrier(2, timeout=5)

        def receive(profile):
            raw = self.submission(challenge, profile=profile)
            ledger = self.reopen()
            gate.wait()
            try:
                return ledger.consume(raw)
            except FixtureRejection as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(receive, ("fixture-valid", "fixture-revoked-key")))
        self.assertEqual(sum(isinstance(x, dict) for x in results), 1)
        self.assertIn("R9_CONFLICTING_REPLAY", results)

    def test_foreign_database_not_modified(self):
        self.path = self.path.parent / "foreign.sqlite"
        self.path.touch(mode=0o600)
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("CREATE TABLE unrelated (item TEXT)")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(FixtureRejection, "R9_FIXTURE_DATABASE_MISMATCH"):
            self.reopen()
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
