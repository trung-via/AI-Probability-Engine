"""Synthetic transaction evidence for G04 R10; not independent custody proof."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from ape.core import fingerprint
from ape.custody import CustodyError, Ledger, MIN_TEST_ROWS


class ReleaseTransactionTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db = Path(work.name) / "synthetic.sqlite"
        ledger = Ledger(self.db)
        ids = [f"r10-public-{i}" for i in range(MIN_TEST_ROWS)]
        view = ledger.register({
            "protocol": {
                "protocol_id": "r10-public-fixture",
                "protocol_digest": fingerprint("test protocol"),
                "split_digest": fingerprint("test split"),
                "dataset_digest": fingerprint("public fixture"),
                "disclosure_policy_digest": fingerprint("local test projection"),
                "test_ids": ids,
                "epsilon": .01,
                "release_decimals": 2,
            },
            "outcomes": [[key, i % 2] for i, key in enumerate(ids)],
        })
        frozen = ledger.freeze({
            "protocol_id": view["protocol_id"],
            "view_digest": fingerprint(view),
            **{f"{field}_digest": fingerprint(field)
               for field in ("candidate", "model", "code", "config")},
            "predictions": [[key, .5] for key in ids],
        })
        self.request = {
            "protocol_id": view["protocol_id"],
            "freeze_digest": frozen["freeze_digest"],
            # This is a synthetic identifier, not a signature or authority.
            "release_approval_digest": fingerprint("fixture approval A"),
        }

    def release_states(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return [row[0] for row in conn.execute(
                "SELECT status FROM audit WHERE operation='release' ORDER BY seq"
            )]

    def test_audit_write_failure_rolls_back_result_before_commit(self):
        # Simulate a storage failure at the second write of the same
        # transaction, without changing either the production code or data.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("""
                CREATE TRIGGER r10_fixture_audit_unavailable BEFORE INSERT ON audit
                WHEN NEW.operation = 'release' AND NEW.status = 'released'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated write failure');
                END
            """)
        with self.assertRaisesRegex(CustodyError, "^custody request rejected$"):
            Ledger(self.db).release(self.request)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            state = conn.execute("""
                SELECT report, report_digest, release_approval_digest,
                       private_scores, private_scores_digest FROM protocols
            """).fetchone()
            conn.execute("DROP TRIGGER r10_fixture_audit_unavailable")
        self.assertEqual(state, (None,) * 5)
        self.assertEqual(self.release_states(), ["rejected"])

        result = Ledger(self.db).release(self.request)
        self.assertEqual(result["brier"], .25)
        self.assertEqual(result["freeze_digest"], self.request["freeze_digest"])
        self.assertEqual(self.release_states(), ["rejected", "released"])

    def test_response_loss_after_commit_retrieves_without_rescoring(self):
        Ledger(self.db).release(self.request)  # Caller discards the response.
        self.assertEqual(self.release_states(), ["released"])

        with patch("ape.custody.binary_brier",
                   side_effect=AssertionError("committed retry must not rescore")), \
             patch("ape.custody.binary_log_loss",
                   side_effect=AssertionError("committed retry must not rescore")):
            result = Ledger(self.db).release(self.request)
            with self.assertRaisesRegex(CustodyError, "^custody request rejected$"):
                Ledger(self.db).release({
                    **self.request, "release_approval_digest": fingerprint("changed approval"),
                })

        with closing(sqlite3.connect(self.db)) as conn:
            persisted = conn.execute("SELECT report_digest FROM protocols").fetchone()[0]
        self.assertEqual(persisted, fingerprint(result))
        self.assertEqual(result["count"], MIN_TEST_ROWS)
        self.assertEqual(result["release_approval_digest"],
                         self.request["release_approval_digest"])
        self.assertEqual(set(result), {
            "version", "protocol_id", "view_digest", "prediction_digest",
            "candidate_digest", "model_digest", "code_digest", "config_digest",
            "freeze_digest", "sealed_commitment", "count", "brier", "log_loss",
            "epsilon", "release_decimals", "disclosure_policy_digest",
            "release_approval_digest",
        })
        self.assertEqual(self.release_states(), ["released", "retry", "rejected"])

    def test_conflicting_concurrent_requests_commit_one_result(self):
        requests = [self.request, {
            **self.request, "release_approval_digest": fingerprint("fixture approval B"),
        }]
        ready = Barrier(len(requests))

        def attempt(request):
            ledger = Ledger(self.db)
            ready.wait(timeout=30)
            try:
                return ledger.release(request)
            except CustodyError:
                return None

        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            results = list(pool.map(attempt, requests))
        winners = [(request, report) for request, report in zip(requests, results)
                   if report is not None]
        self.assertEqual(len(winners), 1)
        request, report = winners[0]
        self.assertEqual(report["release_approval_digest"],
                         request["release_approval_digest"])
        self.assertCountEqual(self.release_states(), ["released", "rejected"])
        self.assertEqual(Ledger(self.db).release(request), report)
        self.assertCountEqual(self.release_states(), ["released", "rejected", "retry"])


if __name__ == "__main__":
    unittest.main()
