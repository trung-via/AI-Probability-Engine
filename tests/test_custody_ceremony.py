"""Synthetic local rehearsal only; mocked denial is not real isolation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ape.core import fingerprint
from tools import custody_ceremony as ceremony


class CeremonyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_same_account_blocked_and_actual_restart(self):
        prepared = ceremony.prepare(self.state)
        ident = prepared["ceremony_id"]
        self.assertEqual(prepared["status"], "SENTINEL_CREATED")
        probe = ceremony.probe(self.state, ident)
        self.assertEqual(probe["status"], "BLOCKED_ACCESSIBLE")
        self.assertEqual(probe["listing"], "ACCESSIBLE")
        self.assertEqual(probe["sentinel_read"], "ACCESSIBLE")
        result = ceremony.rehearse(self.state, ident)
        self.assertEqual(result["status"], "SYNTHETIC_REHEARSAL_PASS")
        self.assertTrue(result["restart_retry_identical"] and result["changed_freeze_rejected"])
        self.assertEqual(result["release_events"], 1)
        self.assertEqual(result["aggregate"]["brier"], .25)
        for record in (prepared, probe, result):
            self.assertEqual(record["gate"], ceremony.GATE)
            digest = record["record_digest"]
            self.assertEqual(digest, fingerprint({k: v for k,v in record.items() if k!="record_digest"}))
            self.assertNotIn(str(self.state), json.dumps(record))
        for private in ("outcomes", "predictions", "salt", "private_scores"):
            self.assertNotIn(private, result)
        with self.assertRaises(FileExistsError):
            ceremony.rehearse(self.state, ident)

    def test_mocked_denial_never_promotion(self):
        ident = "a"*32
        with patch.object(ceremony.os, "scandir", side_effect=PermissionError), patch.object(
                ceremony, "_read_marker", side_effect=PermissionError):
            result = ceremony.probe(self.state, ident)
        self.assertEqual(result["status"], "DENIAL_OBSERVED_NOT_ATTESTED")
        self.assertEqual(result["gate"], ceremony.GATE)

    def test_missing_and_wrong_marker_not_denied(self):
        ident = "b"*32
        result = ceremony.probe(self.state/"absent", ident)
        self.assertEqual(result["status"], "INCONCLUSIVE")
        self.assertEqual(result["sentinel_read"], "UNAVAILABLE")
        path = ceremony._sentinel(self.state, ident)
        path.write_text("not expected")
        result = ceremony.probe(self.state, ident)
        self.assertEqual(result["sentinel_read"], "INCONCLUSIVE_MISMATCH")
        with self.assertRaises(ValueError):
            ceremony.rehearse(self.state, ident)
        self.assertFalse(list(self.state.glob("*.sqlite")))

    def test_reject_repo_and_invalid_id(self):
        with self.assertRaises(ValueError):
            ceremony.prepare(ceremony.ROOT)
        with self.assertRaises(ValueError):
            ceremony.probe(self.state, "../etc")
        with self.assertRaises(ValueError):
            ceremony.prepare("relative")

    def test_cli_blocked_exit_and_no_path_leak(self):
        prepared = ceremony.prepare(self.state)
        proc = subprocess.run([sys.executable, "-m", "tools.custody_ceremony",
                               "--state-dir", str(self.state), "probe", "--ceremony-id",
                               prepared["ceremony_id"]], capture_output=True,text=True,timeout=30)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)["status"], "BLOCKED_ACCESSIBLE")
        self.assertNotIn(str(self.state), proc.stdout)
        self.assertEqual(proc.stderr, "")
