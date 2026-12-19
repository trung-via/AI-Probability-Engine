"""Synthetic-only fixtures; no real holdout labels or external identity claim."""
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from ape.core import fingerprint
from ape.custody import CustodyError, Ledger, MIN_TEST_ROWS, VERSION


class CustodyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "private.sqlite"
        self.ledger = Ledger(self.db)
        self.ids = [f"s{i:02d}" for i in range(MIN_TEST_ROWS)]
        self.outcomes = [[key, i % 2] for i, key in enumerate(self.ids)]
        self.req = {"protocol": {"protocol_id": "synthetic-a", "protocol_digest": "a"*64,
                                 "split_digest": "b"*64, "dataset_digest": "c"*64,
                                 "test_ids": self.ids, "epsilon": .01,
                                 "disclosure_policy_digest": "2"*64, "release_decimals": 2},
                    "outcomes": self.outcomes}

    def freeze_input(self):
        view = self.ledger.register(self.req)
        return {"protocol_id": view["protocol_id"], "view_digest": fingerprint(view),
                "candidate_digest": "d"*64, "model_digest": "e"*64,
                "code_digest": "f"*64, "config_digest": "1"*64,
                "predictions": [[key, .75 if label else .25] for key, label in self.outcomes]}

    def freeze_release(self):
        req = self.freeze_input()
        receipt = self.ledger.freeze(req)
        return req, {"protocol_id": req["protocol_id"], "freeze_digest": receipt["freeze_digest"], "release_approval_digest": "3"*64}

    def test_restart_and_canonical_retries(self):
        req, release = self.freeze_release()
        report = self.ledger.release(release)
        self.assertEqual(report["brier"], .06)
        with closing(sqlite3.connect(self.db)) as c, c:
            scores = json.loads(c.execute("SELECT private_scores FROM protocols").fetchone()[0])
        self.assertEqual(scores["brier"], .0625)
        with self.assertRaises(CustodyError):
            self.ledger.release({**release, "release_approval_digest": "4"*64})
        self.assertEqual(report["version"], VERSION)
        reopened = Ledger(self.db)
        req["predictions"].reverse()
        self.assertEqual(reopened.freeze(req)["freeze_digest"], release["freeze_digest"])
        self.assertEqual(reopened.release(release), report)
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute("SELECT count(*) FROM audit WHERE status='released'").fetchone()[0], 1)

    def test_projection_no_private_fields(self):
        view = self.ledger.register(self.req)
        req, release = self.freeze_release()
        report = self.ledger.release(release)
        with closing(sqlite3.connect(self.db)) as c, c:
            salt, private_fp = c.execute("SELECT salt,outcome_fingerprint FROM protocols").fetchone()
        for public in (view, self.ledger.freeze(req), report):
            serialized = json.dumps(public)
            for value in (salt, private_fp):
                self.assertNotIn(value, serialized)
            for field in ("salt", "outcomes", "predictions", "outcome_fingerprint"):
                self.assertNotIn(field, public)

    def test_invalid_and_changed_protocol(self):
        self.ledger.register(self.req)
        for field, value in (("epsilon", 0), ("epsilon", 1e-300),
                             ("protocol_digest", "no"), ("release_decimals", 5), ("dataset_digest", "d"*64)):
            bad = copy.deepcopy(self.req)
            bad["protocol"][field] = value
            with self.assertRaises(CustodyError):
                self.ledger.register(bad)
        bad = copy.deepcopy(self.req)
        bad["outcomes"][0][1] = True
        with self.assertRaises(CustodyError):
            self.ledger.register(bad)
        bad = copy.deepcopy(self.req)
        bad["outcomes"][0][0] = "UNKNOWN"
        with self.assertRaises(CustodyError):
            self.ledger.register(bad)

    def test_small_cohort_rejected(self):
        bad = copy.deepcopy(self.req)
        bad["protocol"]["test_ids"] = self.ids[:-1]
        bad["outcomes"] = self.outcomes[:-1]
        with self.assertRaises(CustodyError):
            self.ledger.register(bad)

    def test_alias_and_partial_overlap_rejected(self):
        self.ledger.register(self.req)
        for overlap in (True, False):
            alt = copy.deepcopy(self.req)
            alt["protocol"]["protocol_id"] = "different"
            alt["protocol"]["dataset_digest"] = "0"*64
            if overlap:
                alt["protocol"]["test_ids"][0] = "new"
                alt["outcomes"][0][0] = "new"
            with self.assertRaises(CustodyError):
                Ledger(self.db).register(alt)
        # Disjoint globally stable IDs accepted.
        alt = copy.deepcopy(self.req)
        alt["protocol"]["protocol_id"] = "disjoint"
        alt["protocol"]["test_ids"] = ["other-"+k for k in self.ids]
        alt["outcomes"] = [["other-"+k,y] for k,y in self.outcomes]
        self.assertEqual(Ledger(self.db).register(alt)["protocol_id"], "disjoint")

    def test_invalid_and_changed_freeze(self):
        req = self.freeze_input()
        changes = [("view_digest", "0"*64), ("candidate_digest", "bad"),
                   ("predictions", [[k, 2] for k in self.ids]),
                   ("predictions", [[k, float("nan")] for k in self.ids]),
                   ("predictions", [[k, True] for k in self.ids]),
                   ("predictions", req["predictions"][:-1]),
                   ("predictions", [req["predictions"][0]]*len(self.ids))]
        for key, value in changes:
            bad = {**req, key: value}
            with self.assertRaises(CustodyError):
                self.ledger.freeze(bad)
        receipt = self.ledger.freeze(req)
        for k, v in (("model_digest", "0"*64), ("config_digest", "0"*64),
                     ("predictions", [[k,.5] for k in self.ids])):
            with self.assertRaises(CustodyError):
                Ledger(self.db).freeze({**req,k:v})
        with self.assertRaises(CustodyError):
            self.ledger.release({"protocol_id": req["protocol_id"], "freeze_digest": "0"*64, "release_approval_digest": "3"*64})
        self.ledger.release({"protocol_id": req["protocol_id"], "freeze_digest": receipt["freeze_digest"], "release_approval_digest": "3"*64})
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertGreaterEqual(c.execute("SELECT count(*) FROM audit WHERE status='rejected'").fetchone()[0], 11)

    def test_release_unfrozen_rejected(self):
        self.ledger.register(self.req)
        with self.assertRaises(CustodyError):
            self.ledger.release({"protocol_id": "synthetic-a", "freeze_digest": "0"*64, "release_approval_digest": "3"*64})

    def test_concurrent_process_release(self):
        _, req = self.freeze_release()
        inp = Path(self.tmp.name)/"release.json"
        inp.write_text(json.dumps(req))
        cmd = [sys.executable, "-m", "ape.custody", "--db", str(self.db), "release", "--input", str(inp)]
        def attempt(_):
            return subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        self.assertTrue(all(r.returncode == 0 and not r.stderr for r in results))
        self.assertEqual(len({r.stdout for r in results}), 1)
        with closing(sqlite3.connect(self.db)) as c, c:
            self.assertEqual(c.execute("SELECT count(*) FROM audit WHERE status='released'").fetchone()[0], 1)

    def test_conflicting_concurrent_freezes(self):
        req = self.freeze_input()
        alt = {**req, "candidate_digest": "0"*64}
        def attempt(v):
            try:
                return Ledger(self.db).freeze(v)
            except CustodyError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [req,alt]))
        self.assertEqual(sum(r is not None for r in results), 1)

    def test_tampered_persistence_fail_closed(self):
        _, release = self.freeze_release()
        self.ledger.release(release)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE protocols SET report='{}'")
        with self.assertRaises(CustodyError):
            Ledger(self.db).release(release)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE protocols SET outcomes='[]'")
        with self.assertRaises(CustodyError):
            self.ledger.view({"protocol_id":"synthetic-a"})

    def test_crafted_prediction_coarse_disclosure_not_exact(self):
        req = self.freeze_input()
        req["predictions"] = [[k, (1-2**(-i))/2] for i,k in enumerate(self.ids,1)]
        receipt = self.ledger.freeze(req)
        report = self.ledger.release({"protocol_id":"synthetic-a",
                                      "freeze_digest":receipt["freeze_digest"],
                                      "release_approval_digest":"3"*64})
        with closing(sqlite3.connect(self.db)) as c, c:
            exact = json.loads(c.execute("SELECT private_scores FROM protocols").fetchone()[0])
        self.assertEqual(report["brier"],round(exact["brier"],2))
        self.assertNotEqual(report["brier"],exact["brier"])
        self.assertNotIn("private_scores",report)

    def test_cli_no_echo_malformed_input(self):
        inp = Path(self.tmp.name)/"bad.json"
        inp.write_text('{"SECRET_LABEL_TEXT":Infinity}')
        result = subprocess.run([sys.executable,"-m","ape.custody","--db",str(self.db),
                                 "register","--input",str(inp)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,2)
        self.assertEqual(result.stdout,"")
        self.assertEqual(result.stderr,"custody request rejected\n")

    @unittest.skipUnless(os.name == "posix", "POSIX permission-mode check only")
    def test_nonprivate_path_rejected(self):
        child = Path(self.tmp.name)/"open"
        child.mkdir(mode=0o755)
        with self.assertRaises(CustodyError):
            Ledger(child/"db")
        self.db.chmod(0o644)
        with self.assertRaises(CustodyError):
            Ledger(self.db)
