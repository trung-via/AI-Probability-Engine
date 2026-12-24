import contextlib
import copy
import hashlib
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest

from ape.core import canonical_json, code_fingerprint, fingerprint, parse_json
from ape.dashboard import (MAX_RECEIPTS, MAX_RECEIPT_BYTES, main, read_receipts,
                           render_markdown, summarize_receipts, summarize_registry)
from ape.research_memory import Registry, seal_exploratory_receipt
from tools.f06_bounded_loop import run_fixture


def receipt(kind="binary"):
    if kind == "binary":
        scores = {"baseline": {"brier": .25, "log_loss": .7},
                  "candidate": {"brier": .2, "log_loss": .6}}
    else:
        scores = {a: {"mean_pinball": .2, "wis": .4, "outer_interval_coverage": .8,
                      "outer_interval_mean_width": 1.} for a in ("baseline", "candidate")}
    return seal_exploratory_receipt({
        "kind": kind, "protocol_sha256": "a"*64, "source_sha256": "b"*64,
        "model_sha256": "c"*64, "baseline_sha256": "d"*64, "scores": scores,
        "paired_bootstrap_ci": None, "paired_count": 4, "adverse_count": 1,
        "trial_count": 1, "disposition": "PROMISING_UNCERTAIN",
        "formal_gate_advanced": False,
    })


def register_fixture(root):
    raw = (canonical_json({"entity": "synthetic", "event_at": "2020-01-01T00:00:00Z",
                           "available_at": "2020-01-01T00:00:00Z",
                           "revision_id": "r1", "value": 0}) + "\n").encode()
    dataset = root / "dataset.jsonl"
    dataset.write_bytes(raw)
    cutoff = "2020-04-01T00:00:00Z"
    manifest = {"schema_version": "0.1", "dataset_id": "fixture", "sha256": hashlib.sha256(raw).hexdigest(),
                "source": "synthetic", "cutoff": cutoff, "row_count": 1,
                "license_status": "SYNTHETIC", "timezone": "UTC"}
    spec = {"schema_version": "0.1", "research_id": "fixture", "dataset_sha256": manifest["sha256"],
            "code_sha256": code_fingerprint(), "hypothesis": "fixture", "null_hypothesis": "fixture",
            "primary_metric": "brier", "baseline": "constant", "cutoff": cutoff,
            "train_end": "2020-01-01T00:00:00Z", "calibration_end": "2020-02-01T00:00:00Z",
            "test_start": "2020-03-01T00:00:00Z", "horizon_sessions": 1, "mde": .1,
            "alpha": .05, "power": .8, "trial_budget": 1, "seed": 1}
    path = root / "registry.sqlite"
    reg = Registry(path)
    digest = reg.register(spec, manifest, dataset)
    result = reg.run("fixture")
    # Registry methods close connections before returning; a fresh instance reopens.
    fresh = Registry(path)
    assert fresh.register(spec, manifest, dataset) == digest
    assert fresh.run("fixture") == fresh.report("fixture") == result
    return path, result


class DashboardTests(unittest.TestCase):
    def test_counts_and_order_independent_digest(self):
        first, second = receipt(), receipt("quantile")
        before = canonical_json([first, second])
        report = summarize_receipts([first, second])
        self.assertEqual(report, summarize_receipts((second, first)))
        self.assertEqual(report["by_kind"], {"binary": 1, "quantile": 1})
        self.assertEqual(report["by_disposition"], {"PROMISING_UNCERTAIN": 2})
        self.assertEqual([report[k] for k in ("receipt_count", "trial_count", "paired_count",
                                             "adverse_count")], [2, 2, 8, 2])
        self.assertFalse(report["formal_gates_advanced"])
        self.assertEqual(report["receipt_sha256s"],
                         sorted([first["receipt_sha256"], second["receipt_sha256"]]))
        self.assertEqual(report["report_sha256"],
                         fingerprint({k: v for k, v in report.items() if k != "report_sha256"}))
        self.assertEqual(before, canonical_json([first, second]))
        self.assertEqual(0, summarize_receipts([])["receipt_count"])

    def test_invalid_receipt_batch_fails_closed(self):
        for invalid in (dict(receipt(), trial_count=9),
                        dict(receipt(), version="APE.ExploratoryReceipt.v2"),
                        dict(receipt(), formal_gate_advanced=True),
                        None, []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                summarize_receipts([receipt(), invalid])
        with self.assertRaises(ValueError):
            summarize_receipts([receipt(), receipt()])
        with self.assertRaises(ValueError):
            summarize_receipts([None] * (MAX_RECEIPTS+1))
        with self.assertRaises(ValueError):
            summarize_receipts(iter([receipt()]))

    def test_markdown_sanitized_and_tamper_rejection(self):
        report = summarize_receipts([receipt(), receipt("quantile")])
        md = render_markdown(report)
        self.assertIn("Exploratory counts only", md)
        self.assertIn("| Paired cases | 8 |", md)
        self.assertIn(report["report_sha256"], md)
        self.assertNotIn("model_sha256", md)
        self.assertNotIn("scores", md)
        changed = copy.deepcopy(report)
        changed["by_disposition"] = {"private/path<script>": 2}
        changed["report_sha256"] = fingerprint({k: v for k, v in changed.items() if k != "report_sha256"})
        for bad in (changed, dict(report, paired_count=99), dict(report, formal_gates_advanced=True)):
            with self.assertRaises(ValueError):
                render_markdown(bad)
        swapped = dict(report, by_kind={"quantile": 1, "binary": 1})
        self.assertEqual(md, render_markdown(swapped))

    def test_rehashed_impossible_aggregate_rejected(self):
        empty = summarize_receipts([])
        valid = summarize_receipts([receipt()])
        for bad in (dict(empty, trial_count=1), dict(empty, paired_count=1),
                    dict(valid, trial_count=0), dict(valid, paired_count=0, adverse_count=0),
                    dict(summarize_receipts([receipt(), receipt("quantile")]), paired_count=1)):
            bad["report_sha256"] = fingerprint({k: v for k, v in bad.items() if k != "report_sha256"})
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render_markdown(bad)

    def test_local_file_and_cli_failure_is_atomic_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good = root / "good.json"
            good.write_text(canonical_json(receipt()), encoding="utf-8")
            large = root / "private-large.json"
            large.write_bytes(b" " * (MAX_RECEIPT_BYTES+1))
            corrupt = root / "private-corrupt.json"
            corrupt.write_text('{"version":', encoding="utf-8")
            dupkey = root / "private-duplicate-key.json"
            dupkey.write_text('{"version":"one","version":"two"}', encoding="utf-8")
            for bad in (large, corrupt, dupkey, root / "private-missing.json", root, good):
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    self.assertEqual(main(["--receipts", str(good), str(bad)]), 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertNotIn(str(root), stderr.getvalue())
            self.assertEqual(read_receipts([good]), [receipt()])
            with self.assertRaises(ValueError):
                read_receipts([good] * (MAX_RECEIPTS+1))
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--receipts", str(good)]), 0)
            self.assertIn("Receipts | 1", stdout.getvalue())
            self.assertNotIn(str(root), stdout.getvalue())

    def test_registry_reopen_read_only_and_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path, result = register_fixture(root)
            good = root / "receipt.json"
            good.write_text(canonical_json(receipt()), encoding="utf-8")
            before = path.read_bytes(), path.stat().st_mtime_ns, sorted(p.name for p in root.iterdir())
            self.assertEqual(summarize_registry(path), {"registered_count": 1, "run_count": 1})
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(["--receipts", str(good), "--registry", str(path)]), 0)
            self.assertIn("| Registered | 1 |", stdout.getvalue())
            self.assertIn("| Runs | 1 |", stdout.getvalue())
            self.assertNotIn(str(root), stdout.getvalue())
            self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns,
                                      sorted(p.name for p in root.iterdir())))
            self.assertEqual(Registry(path).report("fixture"), result)

    def test_corrupt_registry_and_receipt_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path, _ = register_fixture(root)
            clean = path.read_bytes()
            for name, raw in (("truncated.sqlite", clean[:100]), ("invalid.sqlite", b"Not SQLite"),
                              ("empty.sqlite", b"")):
                broken = root / name
                broken.write_bytes(raw)
                before = broken.stat().st_mtime_ns
                with self.assertRaises((sqlite3.Error, ValueError)):
                    summarize_registry(broken)
                self.assertEqual(raw, broken.read_bytes())
                self.assertEqual(before, broken.stat().st_mtime_ns)
            with self.assertRaises(FileNotFoundError):
                summarize_registry(root / "missing.sqlite")
            self.assertFalse((root / "missing.sqlite").exists())
            invalid_json = root / "logical.sqlite"
            invalid_json.write_bytes(clean)
            with contextlib.closing(sqlite3.connect(invalid_json)) as conn, conn:
                conn.execute("UPDATE runs SET report='{'")
            with self.assertRaises(ValueError):
                Registry(invalid_json).report("fixture")
            # Registry aggregate counts are independent of receipt/content checks.
            sidecar = Path(str(path) + "-wal")
            sidecar.write_bytes(b"synthetic incomplete journal")
            with self.assertRaises(ValueError):
                summarize_registry(path)
            self.assertEqual(path.read_bytes(), clean)

    def test_registry_rejects_fake_schema_or_orphan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fake = root / "fake.sqlite"
            with contextlib.closing(sqlite3.connect(fake)) as conn, conn:
                conn.execute("CREATE TABLE experiments (research_id TEXT, fingerprint TEXT, payload TEXT)")
                conn.execute("CREATE TABLE runs (research_id TEXT, fingerprint TEXT, report TEXT)")
                conn.execute("INSERT INTO experiments VALUES ('registered','x','{}')")
                conn.execute("INSERT INTO runs VALUES ('orphan','x','{}')")
            # Superficially valid names/counts, no actual PK/FK protections.
            before = fake.read_bytes(), fake.stat().st_mtime_ns
            with self.assertRaises(ValueError):
                summarize_registry(fake)
            self.assertEqual(before, (fake.read_bytes(), fake.stat().st_mtime_ns))
            actual, _ = register_fixture(root)
            orphan = root / "orphan.sqlite"
            orphan.write_bytes(actual.read_bytes())
            with contextlib.closing(sqlite3.connect(orphan)) as conn, conn:
                conn.execute("PRAGMA foreign_keys=OFF")
                conn.execute("DELETE FROM runs")
                conn.execute("INSERT INTO runs VALUES ('orphan','x','{}')")
            before = orphan.read_bytes(), orphan.stat().st_mtime_ns
            with self.assertRaises(ValueError):
                summarize_registry(orphan)
            self.assertEqual(before, (orphan.read_bytes(), orphan.stat().st_mtime_ns))

    def test_actual_f06_restart_from_serialized_receipts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture = run_fixture()
            paths = []
            for i, text in enumerate(fixture["receipts"]):
                path = root / f"receipt-{i}.json"
                path.write_text(text, encoding="utf-8")
                paths.append(path)
            original = summarize_receipts(read_receipts(paths))
            self.assertEqual(original, summarize_receipts(read_receipts(list(reversed(paths)))))
            self.assertEqual(original["receipt_count"], 3)
            self.assertEqual(original["trial_count"], fixture["trials_used"])
            self.assertEqual(original["paired_count"], 12)
            self.assertEqual(original["adverse_count"], 5)
            self.assertEqual(fixture, run_fixture())  # deterministic, bounded rerun
            paths[1].write_text(fixture["receipts"][1][:-1], encoding="utf-8")
            with self.assertRaises(ValueError):
                summarize_receipts(read_receipts(paths))
            paths[1].write_text(fixture["receipts"][1], encoding="utf-8")
            self.assertEqual(original, summarize_receipts(read_receipts(paths)))


if __name__ == "__main__":
    unittest.main()
