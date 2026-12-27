import copy
from contextlib import closing
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ape.core import canonical_json, fingerprint, parse_json
from ape.research_memory import seal_research_memory, research_replay_key, seal_exploratory_receipt
from ape import research_loop_v3 as loop
from tools.run_research_loop_v3 import demo_tasks, run_demo


def memory_fixture():
    """Structural reference-only fixture; no actual historical source claim."""
    text = "Synthetic receipt reference; no original experiment or causal verification."
    body = {"version": "APE.ResearchMemory.v1", "provenance_status": "STRUCTURAL_ONLY_NOT_ARCHIVE_ATTESTED",
            "source_archive_sha256": "a" * 64,
            "source_member_sha256s": {k: "b" * 64 for k in
                                      ("research_inventory.json", "algorithm_capability_matrix.json",
                                       "integration_backlog.json", "research_gap_report.md")},
            "inventory_base": "fixture",
            "records": [{"research_id": "P97", "family": "LOTTERY", "method": "uniform",
                         "cohort": "prior closed fixture", "summary": "negative reference",
                         "receipt_ids": [101], "primary_receipt_id": 101, "variants": [],
                         "configuration_source": "fixture reference", "transfer_scope": "new cohort only",
                         "integration": None, "reported_artifact_ids": [], "reported_digest_tokens": [],
                         "original_study_artifacts": "REFERENCE_ONLY_NOT_REOPENED", "claims": [],
                         "origin": "SUPPLEMENTAL"}],
            "receipts": [{"id": 101,
                          "url": "https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-101",
                          "created_at": "2026-12-01T00:00:00Z", "body": text,
                          "body_sha256": hashlib.sha256(text.encode()).hexdigest(),
                          "text_sources": ["SUPPLIED_RECEIPT_TEXT"]}],
            "capabilities": [], "p91_unique_receipts": 0, "p91_associations": 0, "p91_variants": 0,
            "formal_gates_advanced": False}
    return seal_research_memory(body)


def item(checkpoint, pid):
    return next(x for x in checkpoint["items"] if x["proposal_id"] == pid)


class ResearchLoopV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "batch.sqlite"
        self.memory = memory_fixture()
        self.tasks = demo_tasks(self.memory)

    def tearDown(self):
        self.tmp.cleanup()

    def init(self, tasks=None, budget=3):
        return loop.initialize_batch(self.path, self.memory, budget, self.tasks if tasks is None else tasks)

    def test_plan_determinism_and_stable_identity(self):
        p = loop.prepare_batch(self.memory, 3, self.tasks)
        self.assertEqual(p, loop.prepare_batch(self.memory, 3, list(reversed(self.tasks))))
        task = copy.deepcopy(self.tasks[2])
        task["proposal"]["proposal_id"] = "new label only"
        task["impact"] = 0
        a = loop.prepare_batch(self.memory, 3, [self.tasks[2]])["tasks"][0]
        b = loop.prepare_batch(self.memory, 3, [task])["tasks"][0]
        self.assertEqual(a["hypothesis_id"], b["hypothesis_id"])
        with self.assertRaises(ValueError):
            loop.prepare_batch(self.memory, 3, [self.tasks[2], task])

    def test_duplicate_and_material_novelty_same_context(self):
        dup = copy.deepcopy(self.tasks[0])
        new = copy.deepcopy(dup)
        new["proposal"].update(proposal_id="new context hypothesis", material_novelty=True,
                               novelty="new independent delayed-label hypothesis")
        new["hypothesis"] = "material new synthetic fixture hypothesis"
        p = loop.prepare_batch(self.memory, 3, [dup, new])
        statuses = {r["task"]["proposal"]["proposal_id"]: (r["initial_status"],r["ranking_status"]) for r in p["tasks"]}
        self.assertEqual(statuses["demo-duplicate"], ("DUPLICATE","DUPLICATE_REVIEW_EXISTING"))
        self.assertEqual(statuses["new context hypothesis"], ("READY","SAME_CONTEXT_REVIEW"))
        new["proposal"]["replay_of"]["replay_key"] = "0" * 64
        with self.assertRaises(ValueError):
            loop.prepare_batch(self.memory, 3, [new])

    def test_fixture_rights_and_protocol_frozen(self):
        task = copy.deepcopy(self.tasks[2])
        task["protocol"]["baseline"]["probability"] = .99
        self.assertEqual(loop.prepare_batch(self.memory, 3, [task])["tasks"][0]["initial_status"], "REFUSED")
        task = copy.deepcopy(self.tasks[2])
        task["protocol"]["fixture_id"] = "shell"
        self.assertEqual(loop.prepare_batch(self.memory, 3, [task])["tasks"][0]["initial_status"], "REFUSED")
        task = copy.deepcopy(self.tasks[2])
        task["execution_scope"] = "EXTERNAL_OR_UNKNOWN"
        self.init([task])
        with patch.object(loop, "_execute_fixture") as executor:
            r = loop.run_batch(self.path)
            executor.assert_not_called()
        self.assertEqual(r["items"][0]["status"], "REFUSED")
        self.assertEqual(r["spent_units"], 0)

    def test_idempotent_init_and_conflict(self):
        a = self.init()
        self.assertEqual(a, self.init(list(reversed(self.tasks))))
        changed = copy.deepcopy(self.tasks)
        changed[2]["hypothesis"] = "different hypothesis"
        with self.assertRaises(ValueError):
            self.init(changed)
        self.assertEqual(a, loop.read_checkpoint(self.path))
        with self.assertRaises(ValueError):
            self.init(budget=4)

    def test_actual_demo_checkpoint_and_receipt(self):
        d = run_demo(self.path, self.memory)
        self.assertEqual(item(d["initial"],"demo-duplicate")["status"], "DUPLICATE")
        self.assertEqual(item(d["initial"],"demo-waiting")["status"], "WAITING")
        self.assertEqual(item(d["initial"],"demo-external")["status"], "REFUSED")
        self.assertEqual(d["checkpoint_after_one"]["spent_units"], 2)
        self.assertEqual(item(d["checkpoint_after_one"],"demo-negative")["receipt"]["disposition"], "RETAIN_BASE_STOP")
        self.assertEqual(d["resumed"]["spent_units"], 3)
        self.assertEqual(d["resumed"]["event_count"], 4)
        self.assertEqual(d["resumed"]["stop_reason"], "BATCH_BUDGET_INSUFFICIENT")
        self.assertEqual(d["resumed"], d["repeat"])
        self.assertEqual(d["resumed"], loop.read_checkpoint(self.path))

    def test_interrupted_before_execution_no_replay(self):
        self.init([self.tasks[2], self.tasks[3]])
        with patch.object(loop, "_execute_fixture", side_effect=KeyboardInterrupt) as executor:
            with self.assertRaises(KeyboardInterrupt):
                loop.run_batch(self.path, step_limit=1)
            self.assertEqual(executor.call_count, 1)
        checkpoint = loop.read_checkpoint(self.path)
        self.assertEqual(item(checkpoint, "demo-negative")["status"], "STARTED")
        self.assertEqual(checkpoint["spent_units"], 2)
        with patch.object(loop, "_execute_fixture", wraps=loop._execute_fixture) as executor:
            recovered = loop.run_batch(self.path, recover_interrupted=True)
            self.assertEqual(executor.call_count, 1)
            self.assertEqual(executor.call_args.args[0]["fixture_id"], "POSITIVE_BINARY_V1")
            repeated = loop.run_batch(self.path, recover_interrupted=True)
            self.assertEqual(executor.call_count, 1)
        self.assertEqual(item(recovered, "demo-negative")["status"], "UNKNOWN_EFFECT")
        self.assertIsNone(item(recovered, "demo-negative")["receipt"])
        self.assertEqual(recovered["spent_units"], 3)
        self.assertEqual(recovered, repeated)

    def test_interrupted_after_fixture_before_receipt_no_replay(self):
        self.init([self.tasks[2]], budget=2)
        calls = []
        def fail_after(protocol):
            calls.append(loop._expected_receipt(protocol))
            raise KeyboardInterrupt
        with patch.object(loop, "_execute_fixture", side_effect=fail_after):
            with self.assertRaises(KeyboardInterrupt):
                loop.run_batch(self.path)
        self.assertEqual(len(calls), 1)
        with patch.object(loop, "_execute_fixture") as executor:
            recovered = loop.run_batch(self.path, recover_interrupted=True)
            executor.assert_not_called()
        self.assertEqual(recovered["spent_units"], 2)
        self.assertEqual(recovered["items"][0]["status"], "UNKNOWN_EFFECT")
        self.assertEqual(recovered["event_count"], 2)

    def test_forged_receipt_executor_unknown_not_retry(self):
        self.init([self.tasks[2]], budget=2)
        expected = loop._expected_receipt(self.tasks[2]["protocol"])
        body = {k: v for k, v in expected.items() if k not in ("version", "receipt_sha256")}
        body["scores"]["candidate"]["brier"] = 0.0
        forged = seal_exploratory_receipt(body)
        with patch.object(loop, "_execute_fixture", return_value=forged) as executor:
            result = loop.run_batch(self.path)
            self.assertEqual(executor.call_count, 1)
            self.assertEqual(loop.run_batch(self.path), result)
            self.assertEqual(executor.call_count, 1)
        self.assertEqual(result["items"][0]["status"], "UNKNOWN_EFFECT")
        self.assertEqual(result["spent_units"], 2)

    def test_forged_persisted_receipt_with_recomputed_hash_refused(self):
        self.init([self.tasks[2]], budget=2)
        loop.run_batch(self.path)
        with closing(sqlite3.connect(self.path)) as c, c:
            raw = c.execute("SELECT payload FROM loop_events WHERE seq=2").fetchone()[0]
            event = parse_json(raw)
            body = {k: v for k, v in event["data"]["receipt"].items()
                    if k not in ("version", "receipt_sha256")}
            body["scores"]["candidate"]["brier"] = 0.0
            event["data"]["receipt"] = seal_exploratory_receipt(body)
            c.execute("UPDATE loop_events SET payload=?, digest=? WHERE seq=2",
                      (canonical_json(event), fingerprint(event)))
        with self.assertRaises(ValueError):
            loop.read_checkpoint(self.path)
        with patch.object(loop, "_execute_fixture") as executor:
            with self.assertRaises(ValueError):
                loop.run_batch(self.path)
            executor.assert_not_called()

    def test_malformed_event_and_changed_manifest_refused(self):
        self.init([self.tasks[2]], budget=2)
        loop.run_batch(self.path)
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute("UPDATE loop_events SET payload=? WHERE seq=1", ('{}',))
        with self.assertRaises(ValueError):
            loop.read_checkpoint(self.path)

    def test_budget_and_waiting_never_execute(self):
        self.init([self.tasks[1],self.tasks[4]], budget=2)
        with patch.object(loop, "_execute_fixture") as executor:
            r = loop.run_batch(self.path, recover_interrupted=True)
            executor.assert_not_called()
        self.assertEqual(r["spent_units"], 0)
        self.assertEqual(item(r,"demo-waiting")["status"], "WAITING")
        self.assertEqual(r["stop_reason"], "BATCH_BUDGET_INSUFFICIENT")

    def test_invalid_types_and_missing_path_no_db(self):
        for field, bad in (("cost_units", True), ("impact", -1), ("constraints", [{}])):
            task = copy.deepcopy(self.tasks[2])
            task[field] = bad
            with self.assertRaises(ValueError):
                loop.prepare_batch(self.memory, 3, [task])
        with self.assertRaises(OSError):
            loop.read_checkpoint(self.path)
        self.assertFalse(self.path.exists())

    def test_incomplete_or_unrelated_db_never_recreated(self):
        self.path.write_bytes(b"")
        with self.assertRaises(ValueError):
            self.init()
        self.assertEqual(self.path.read_bytes(), b"")

    def test_concurrent_reservation_no_double_invocation(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Lock
        self.init([self.tasks[2], self.tasks[3]])
        calls = []
        lock = Lock()
        def execute(protocol):
            with lock:
                calls.append(protocol["fixture_id"])
            return loop._expected_receipt(protocol)
        with patch.object(loop, "_execute_fixture", side_effect=execute):
            with ThreadPoolExecutor(max_workers=2) as ex:
                a=ex.submit(loop.run_batch,self.path)
                b=ex.submit(loop.run_batch,self.path)
                a.result()
                b.result()
        final=loop.read_checkpoint(self.path)
        self.assertEqual(sorted(calls), ["NEGATIVE_BINARY_V1","POSITIVE_BINARY_V1"])
        self.assertEqual(final["spent_units"],3)
        self.assertEqual(final["event_count"],4)

    def test_forged_manifest_classification_not_admitted(self):
        self.init([self.tasks[0]], budget=2)
        with closing(sqlite3.connect(self.path)) as c, c:
            raw=c.execute("SELECT payload FROM loop_manifest WHERE id=1").fetchone()[0]
            plan=parse_json(raw)
            plan["tasks"][0]["initial_status"]="READY"
            plan["batch_sha256"]=fingerprint({k:v for k,v in plan.items() if k!="batch_sha256"})
            c.execute("UPDATE loop_manifest SET payload=?,digest=? WHERE id=1",(canonical_json(plan),plan["batch_sha256"]))
        with patch.object(loop,"_execute_fixture") as executor:
            with self.assertRaises(ValueError):
                loop.run_batch(self.path)
            executor.assert_not_called()

    def test_demo_fresh_only_rejects_live_same_intent_without_recovery(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        started, release = Event(), Event()
        self.init()
        actual = loop._execute_fixture
        def blocked(protocol):
            started.set()
            if not release.wait(10):
                raise RuntimeError("fixture test timeout")
            return actual(protocol)
        with patch.object(loop, "_execute_fixture", side_effect=blocked) as executor:
            with ThreadPoolExecutor(max_workers=1) as pool:
                running = pool.submit(loop.run_batch, self.path, step_limit=1)
                try:
                    self.assertTrue(started.wait(10))
                    before = loop.read_checkpoint(self.path)
                    self.assertEqual(item(before,"demo-negative")["status"],"STARTED")
                    with self.assertRaises(ValueError):
                        run_demo(self.path,self.memory)
                    self.assertEqual(loop.read_checkpoint(self.path),before)
                    self.assertEqual(executor.call_count,1)
                finally:
                    release.set()
                terminal=running.result(timeout=10)
            self.assertEqual(executor.call_count,1)
        self.assertEqual(item(terminal,"demo-negative")["status"],"COMPLETED")
        self.assertEqual(item(terminal,"demo-negative")["receipt"]["disposition"],"RETAIN_BASE_STOP")
        self.assertEqual(terminal["event_count"],2)

    def test_demo_requires_fresh_file_even_completed(self):
        d=run_demo(self.path,self.memory)
        before=self.path.read_bytes()
        with patch.object(loop,"_execute_fixture") as executor:
            with self.assertRaises(ValueError):
                run_demo(self.path,self.memory)
            executor.assert_not_called()
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(loop.read_checkpoint(self.path),d["resumed"])
        # Ordinary initialization remains idempotent on this existing batch.
        self.assertEqual(self.init(),d["resumed"])
        with self.assertRaises(ValueError):
            loop.initialize_batch(self.path,self.memory,3,self.tasks,require_new=1)
