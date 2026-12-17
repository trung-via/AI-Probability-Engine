import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import prospective_ceremony as pc


class ProspectiveCeremonyTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "version": pc.VERSION, "synthetic_only": True, "batch_id": "synthetic-1",
            "cutoff": "2030-01-01T00:00:00Z", "issued_at": "2030-01-01T00:01:00Z",
            "epsilon": 1e-6,
            **{key: "a" * 64 for key in pc.DIGEST_FIELDS},
            "rows": [{"target_id": f"t{i:02d}", "target_start": "2030-01-01T00:03:00Z",
                      "target_end": "2030-01-01T00:04:00Z", "candidate_p": 0.1 if i % 2 == 0 else 0.9,
                      "baseline_p": 0.5} for i in range(20)],
        }
        self.frozen = pc.freeze(self.manifest)
        self.expected = {"expected_commit_sha": "b" * 40, "expected_run_id": 12345}
        self.receipt = {"version": pc.VERSION, "synthetic_only": True, "repository": pc.REPOSITORY,
                        "commit_sha": self.expected["expected_commit_sha"],
                        "run_id": self.expected["expected_run_id"], "event": "push",
                        "observed_at": "2030-01-01T00:02:00Z", "commitment": self.frozen["commitment"]}
        self.outcomes = {"version": pc.VERSION, "synthetic_only": True,
                         "commitment": self.frozen["commitment"], "reconciled_at": "2030-01-01T00:06:00Z",
                         "rows": [{"target_id": f"t{i:02d}", "label": i % 2,
                                   "available_at": "2030-01-01T00:05:00Z",
                                   "source_digest": self.manifest["outcome_source_digest"],
                                   "evidence_digest": "c" * 64} for i in range(20)]}

    def check(self, receipt=None, frozen=None, expected=None):
        return pc.check_receipt(self.frozen if frozen is None else frozen,
                                self.receipt if receipt is None else receipt,
                                **(self.expected if expected is None else expected))

    def reconcile(self, outcomes=None, receipt=None):
        return pc.reconcile(self.frozen, self.receipt if receipt is None else receipt,
                            self.outcomes if outcomes is None else outcomes, **self.expected)

    def test_freeze_deterministic_and_normalized(self):
        reordered = copy.deepcopy(self.manifest)
        reordered["rows"].reverse()
        self.assertEqual(pc.freeze(reordered), self.frozen)
        signed_zero = copy.deepcopy(self.manifest)
        signed_zero["rows"][0]["candidate_p"] = -0.0
        zero = copy.deepcopy(signed_zero)
        zero["rows"][0]["candidate_p"] = 0
        self.assertEqual(pc.freeze(signed_zero), pc.freeze(zero))

    def test_invalid_manifest_fields_ids_and_digests(self):
        for field, value in (("synthetic_only", False), ("synthetic_only", 1),
                             ("version", "unknown"), ("batch_id", "../secret"),
                             ("candidate_digest", "X" * 64), ("label", 1), ("epsilon", 0)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                pc.freeze({**self.manifest, field: value})
        missing = self.manifest.copy()
        del missing["protocol_digest"]
        with self.assertRaises(ValueError):
            pc.freeze(missing)

    def test_no_target_outcomes_or_invalid_probabilities(self):
        for field, value in (("label", 1), ("candidate_p", float("nan")),
                             ("candidate_p", float("inf")), ("candidate_p", True),
                             ("baseline_p", 1.1), ("candidate_p", -0.1)):
            with self.subTest(field=field, value=value):
                edited = copy.deepcopy(self.manifest)
                edited["rows"][0][field] = value
                with self.assertRaises(ValueError):
                    pc.freeze(edited)

    def test_cohort_minimum_and_duplicates(self):
        with self.assertRaises(ValueError):
            pc.freeze({**self.manifest, "rows": self.manifest["rows"][:-1]})
        duplicate = self.manifest["rows"][:-1] + [self.manifest["rows"][0]]
        with self.assertRaises(ValueError):
            pc.freeze({**self.manifest, "rows": duplicate})

    def test_chronology_and_canonical_utc(self):
        for field, value in (("cutoff", "2030-01-01T00:01:01Z"),
                             ("cutoff", "2030-01-01T00:00:00+00:00"),
                             ("cutoff", "2030-01-01T00:00:00.0Z"),
                             ("issued_at", "2030-01-01T00:03:00Z")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                pc.freeze({**self.manifest, field: value})
        edited = copy.deepcopy(self.manifest)
        edited["rows"][0]["target_end"] = edited["rows"][0]["target_start"]
        with self.assertRaises(ValueError):
            pc.freeze(edited)

    def test_receipt_never_attests(self):
        checked = self.check()
        self.assertEqual(checked["status"], pc.RECEIPT_STATUS)
        self.assertEqual(checked["gate"], pc.GATE)
        self.assertTrue(checked["synthetic_only"])

    def test_receipt_missing_or_wrong_identity_and_binding(self):
        for field, value in (("repository", "other/repo"), ("event", "manual"),
                             ("run_id", 12346), ("run_id", True), ("commit_sha", "c" * 40),
                             ("commitment", "c" * 64), ("synthetic_only", False),
                             ("signature_verified", True)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.check({**self.receipt, field: value})
        with self.assertRaises(ValueError):
            self.check({})
        with self.assertRaises(ValueError):
            self.check(expected={**self.expected, "expected_run_id": 9999})

    def test_receipt_rejects_boundary_and_backdated(self):
        for time in ("2029-12-31T23:59:59Z", "2030-01-01T00:01:00Z",
                     "2030-01-01T00:03:00Z", "2030-01-01T00:03:01Z"):
            with self.subTest(time=time), self.assertRaises(ValueError):
                self.check({**self.receipt, "observed_at": time})
        earlier = copy.deepcopy(self.manifest)
        earlier["rows"][0]["target_start"] = self.receipt["observed_at"]
        freeze = pc.freeze(earlier)
        with self.assertRaises(ValueError):
            self.check({**self.receipt, "commitment": freeze["commitment"]}, freeze)

    def test_mutated_freeze_rejected_even_if_rehashed(self):
        edited = copy.deepcopy(self.frozen)
        edited["manifest"]["rows"][0]["candidate_p"] = 0.2
        with self.assertRaises(ValueError):
            self.check(frozen=edited)
        with self.assertRaises(ValueError):
            self.check(frozen=pc.freeze(edited["manifest"]))

    def test_reconcile_exact_and_deterministic(self):
        report = self.reconcile()
        self.assertEqual(report["status"], "SYNTHETIC_RECONCILIATION_PASS")
        self.assertEqual(report["receipt_status"], pc.RECEIPT_STATUS)
        self.assertEqual(report["gate"], pc.GATE)
        self.assertEqual(report["aggregate"]["count"], 20)
        self.assertAlmostEqual(report["aggregate"]["candidate"]["brier"], 0.01)
        self.assertAlmostEqual(report["aggregate"]["baseline"]["brier"], 0.25)
        self.assertAlmostEqual(report["aggregate"]["candidate"]["log_loss"], 0.1053605156578263)
        self.assertEqual(report, self.reconcile())
        self.assertEqual(report, self.reconcile({**self.outcomes, "rows": self.outcomes["rows"][::-1]}))

    def test_reconcile_cannot_omit_or_replace_targets(self):
        with self.assertRaises(ValueError):
            self.reconcile({**self.outcomes, "rows": self.outcomes["rows"][:-1]})
        for key in ("t01", "alien"):
            edited = copy.deepcopy(self.outcomes)
            edited["rows"][0]["target_id"] = key
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.reconcile(edited)

    def test_reconcile_validates_availability_labels_and_provenance(self):
        for field, value in (("available_at", "2030-01-01T00:03:59Z"),
                             ("available_at", "2030-01-01T00:06:01Z"),
                             ("label", True), ("label", 2), ("source_digest", "d" * 64),
                             ("evidence_digest", "x"), ("unregistered", "oops")):
            edited = copy.deepcopy(self.outcomes)
            edited["rows"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.reconcile(edited)
        with self.assertRaises(ValueError):
            self.reconcile({**self.outcomes, "reconciled_at": self.manifest["rows"][0]["target_end"]})
        with self.assertRaises(ValueError):
            self.reconcile({**self.outcomes, "commitment": "d" * 64})
        with self.assertRaises(ValueError):
            self.reconcile(receipt={**self.receipt, "observed_at": "2030-01-01T00:04:00Z"})

    def test_cli_success_and_duplicate_key_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(self.manifest), encoding="utf-8")
            cmd = [sys.executable, "-m", "tools.prospective_ceremony", "freeze", "--manifest", str(path)]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), self.frozen)
            path.write_text('{"version":"ape-g04-r4-synthetic","version":"ape-g04-r4-synthetic"}',
                            encoding="utf-8")
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")


    def test_cli_receipt_and_reconciliation_exit_and_aggregate_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in (("frozen", self.frozen), ("receipt", self.receipt),
                                ("outcomes", self.outcomes)):
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            common = ["--frozen", str(root / "frozen.json"),
                      "--receipt", str(root / "receipt.json"),
                      "--expected-commit-sha", self.expected["expected_commit_sha"],
                      "--expected-run-id", str(self.expected["expected_run_id"])]
            base = [sys.executable, "-m", "tools.prospective_ceremony"]
            check = subprocess.run(base + ["check-receipt", *common], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual(json.loads(check.stdout)["status"], pc.RECEIPT_STATUS)
            command = base + ["reconcile", *common, "--outcomes", str(root / "outcomes.json")]
            scored = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(scored.returncode, 0, scored.stderr)
            self.assertEqual(json.loads(scored.stdout), self.reconcile())
            self.assertNotIn('"rows"', scored.stdout)
            self.assertNotIn('"label"', scored.stdout)
            (root / "outcomes.json").write_text(json.dumps({**self.outcomes, "rows": []}),
                                                 encoding="utf-8")
            rejected = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(rejected.stdout, "")
            self.assertEqual(rejected.stderr.strip(), "synthetic prospective request rejected")


if __name__ == "__main__":
    unittest.main()
