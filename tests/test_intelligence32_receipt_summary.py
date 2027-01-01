"""Intelligence 3.2: three published aggregates, not row-level evaluation."""
import copy
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

from ape.core import fingerprint
from ape import research_console_v2 as console
from ape import research_evidence_v2 as ev

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MANIFEST = EXAMPLES / "intelligence32_receipts_manifest.json"
TABLE = EXAMPLES / "intelligence32_receipts.json"
PIN = "f6cab77f2f7c5eb034b9a99c57084e0154fa955cc1a60f2518585439f4600c87"


def sealed(row):
    row["row_sha256"] = fingerprint({k: v for k, v in row.items() if k != "row_sha256"})
    return row


def fixture():
    data = json.loads(TABLE.read_bytes())
    data["scope"] = "SYNTHETIC_FIXTURE"
    for row in data["rows"]:
        row["source"] = None
    # Explicit distinct synthetic values; NEVER presented as published evidence.
    data["rows"][0]["metrics"].update(requested_n=2, paired_n=2, event_n=1,
                                      non_event_n=1, unknown_n=0, a_brier=.2,
                                      b_brier=.1, relative_gain_pct=50)
    data["rows"][1]["metrics"].update(requested_n=3, paired_n=2, event_n=0,
                                      non_event_n=2, unknown_n=1, a_brier=0,
                                      b_brier=.1, relative_gain_pct=None,
                                      b_minus_a_ci7=None, b_minus_a_ci14=None)
    return {**data, "rows": [sealed(x) for x in data["rows"]]}


def write_fixture(directory, body):
    directory = Path(directory)
    t = directory / "table.json"
    m = directory / "manifest.json"
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    t.write_bytes(raw)
    manifest = json.dumps(dict(schema=ev.INTELLIGENCE32_MANIFEST, table_bytes=len(raw),
                               table_sha256=hashlib.sha256(raw).hexdigest())).encode()
    m.write_bytes(manifest)
    return m, hashlib.sha256(manifest).hexdigest(), t


class Intelligence32SummaryTests(unittest.TestCase):
    def test_published_aggregate_exact_zero_and_unknown(self):
        report = ev.read_intelligence32_receipt_summary(MANIFEST, PIN, TABLE)
        w04, w09, router = report["rows"]
        self.assertEqual(w04["metrics"]["relative_gain_pct"], 7.978865)
        self.assertEqual(w04["metrics"]["paired_n"], 3892)
        self.assertIsNone(w04["metrics"]["b_minus_a_ci7"])  # C's CI is not B's
        self.assertEqual(w09["metrics"]["event_n"], 0)
        self.assertEqual(w09["metrics"]["paired_n"], 1257)
        self.assertIsNone(w09["metrics"]["event_ci"])
        self.assertEqual(router["metrics"]["learned_decisions"], 0)
        self.assertEqual(router["metrics"]["considered_decisions"], 12)
        self.assertEqual(router["metrics"]["fallbacks"], 12)
        self.assertIsNone(router["metrics"]["regret"])
        self.assertEqual(router["evidence_kind"], "METADATA_ONLY_NOT_RUN")
        self.assertIn("Giữ mặc định A", report["default_reason_vi"])
        self.assertIn("receipt_at không phải thời điểm khả dụng", report["provenance_vi"])
        for k in ("probability_issued", "job_created", "default_changed", "formal_gate_advanced"):
            self.assertIs(report[k], False)
        self.assertIsNone(report["probability"])
        self.assertTrue(all(r["probability"] is None for r in report["rows"]))

    def test_fixture_distinct_scope_and_exact_zero_baseline(self):
        report = ev.project_intelligence32_receipt_summary(fixture())
        self.assertIn("GIẢ LẬP", report["scope_vi"])
        self.assertEqual(report["rows"][1]["metrics"]["a_brier"], 0)
        self.assertIsNone(report["rows"][1]["metrics"]["relative_gain_pct"])
        self.assertTrue(all(r["source"] is None and r["evidence_kind"] == "SYNTHETIC_FIXTURE"
                            and r["summary_vi"].startswith("GIẢ LẬP") for r in report["rows"]))

    def test_resealing_cannot_change_published_provenance_or_values(self):
        for mutate in (
            lambda b: b["rows"][0]["source"].update(body_sha256="0"*64),
            lambda b: b["rows"][0]["source"].update(artifact_sha256="0"*64),
            lambda b: b["rows"][0]["metrics"].update(relative_gain_pct=8),
            lambda b: b["rows"][1]["metrics"].update(event_n=1),
            lambda b: b["rows"][2]["metrics"].update(regret=0),
            lambda b: b.update(scope="SYNTHETIC_FIXTURE"),
            lambda b: b.update(as_of="2027-01-01T06:00:00Z"),
        ):
            with self.subTest(mutate=mutate):
                b = json.loads(TABLE.read_bytes())
                mutate(b)
                b["rows"] = [sealed(r) for r in b["rows"]]
                with tempfile.TemporaryDirectory() as d:
                    m, pin, t = write_fixture(d, b)
                    with self.assertRaises(ValueError):
                        ev.read_intelligence32_receipt_summary(m, pin, t)

    def test_metadata_fixture_never_invents_learned_decision(self):
        for index, key, val in ((0, "event_n", True), (1, "event_ci", [0,1]),
                                (1, "relative_gain_pct", 0), (2, "learned_decisions", 1),
                                (2, "scored_comparisons", 1), (2, "regret", 0),
                                (2, "fallbacks", 0)):
            b = fixture()
            b["rows"][index]["metrics"][key] = val
            sealed(b["rows"][index])
            with self.subTest(key=key), self.assertRaises(ValueError):
                ev.project_intelligence32_receipt_summary(b)

    def test_pinned_bytes_and_missing_input(self):
        with tempfile.TemporaryDirectory() as d:
            m, pin, t = write_fixture(d, fixture())
            text = t.read_bytes()
            t.write_bytes(text+b" ")
            with self.assertRaisesRegex(ValueError, "SHA/size"):
                ev.read_intelligence32_receipt_summary(m, pin, t)
            t.write_bytes(text)
            m.write_bytes(m.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError, "manifest SHA"):
                ev.read_intelligence32_receipt_summary(m, pin, t)
            m, pin, t = write_fixture(d, fixture())
            t.unlink()
            with self.assertRaises(OSError):
                ev.read_intelligence32_receipt_summary(m, pin, t)

    def test_cli_tk_api_parity_and_no_job(self):
        with tempfile.TemporaryDirectory() as d:
            fixture_args = write_fixture(d, fixture())
            for m, pin, t in ((MANIFEST, PIN, TABLE), fixture_args):
                args = ["--ape3-intelligence-summary","--ape2-manifest",str(m),
                        "--ape2-pin",pin,"--ape2-table",str(t)]
                expected = ev.read_intelligence32_receipt_summary(m, pin, t)
                out = io.StringIO()
                with redirect_stdout(out), patch.object(console, "ask_shared") as dispatch:
                    console.main(args+["--ape2-cli"]); dispatch.assert_not_called()
                self.assertEqual(json.loads(out.getvalue()), expected)
                with patch.object(console,"historical_bundle_gui") as gui, patch.object(console,"ask_shared") as dispatch:
                    console.main(args); dispatch.assert_not_called()
                    self.assertEqual(gui.call_args.args[0], expected)
                with patch("tkinter.Tk"), patch("tkinter.Text") as body, patch("tkinter.ttk.Frame"), \
                     patch("tkinter.ttk.Label") as label, patch("tkinter.ttk.Scrollbar"), \
                     patch("tkinter.ttk.Button") as button:
                    console.historical_bundle_gui(expected)
                    self.assertEqual(json.loads(body.return_value.insert.call_args.args[1]), expected)
                    self.assertEqual(body.return_value.configure.call_args.kwargs["state"], "disabled")
                    button.assert_not_called()
                    self.assertIn(expected["scope_vi"], [x.kwargs.get("text") for x in label.call_args_list])

    def test_mixed_cli_flags_rejected_before_read(self):
        args = ["--ape3-intelligence-summary","--ape2-manifest",str(MANIFEST),
                "--ape2-pin",PIN,"--ape2-table",str(TABLE)]
        for extra in (["--mode","baseline"],["--question","x"],["--ape2-pin",PIN],
                      ["--read-only"],["--result-out","new.json"],["--ape3-intelligence-case"],
                      ["--bundle-cli"],["--ape2-quantile-raw","x"]):
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()), \
                 patch.object(ev,"read_intelligence32_receipt_summary") as reader, \
                 patch.object(console,"ask_shared") as dispatch:
                with self.assertRaises(SystemExit):
                    console.main(args+extra)
                reader.assert_not_called(); dispatch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
