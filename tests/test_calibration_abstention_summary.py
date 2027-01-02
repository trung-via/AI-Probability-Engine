"""True published aggregate receipts, isolated consumer contract and adversarial checks."""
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

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "examples/calibration_abstention_receipts.json"
MANIFEST = ROOT / "examples/calibration_abstention_receipts_manifest.json"
PIN = "5cced01b8c9a6b14cdb32532b3d983539f220b7e38b0e3d799207e49bb2cd8c8"


def actual():
    return json.loads(TABLE.read_text(encoding="utf-8"))


def reseal(row):
    row["row_sha256"] = fingerprint({k:v for k,v in row.items() if k != "row_sha256"})


def args():
    return ["--ape3-calibration-abstention","--ape2-manifest",str(MANIFEST),
            "--ape2-pin",PIN,"--ape2-table",str(TABLE)]


class CalibrationAbstentionSummaryTests(unittest.TestCase):
    def test_three_actual_receipts(self):
        result=ev.read_calibration_abstention_summary(MANIFEST,PIN,TABLE)
        a,b,c=result["rows"]
        self.assertEqual([x["case_id"] for x in (a,b,c)],["INT37_TOKYO_EXTERNAL","INT38_DONOR_OOF","INT38_EXTERNAL"])
        self.assertIn("17 ca không xảy ra",a["answer_vi"])
        self.assertAlmostEqual(a["metrics"]["candidates"][0]["delta_brier_from_reported_scores"],-.00808615)
        self.assertEqual(a["metrics"]["unknown_n"],1)
        self.assertIn("trước khi nhận nhãn held",b["answer_vi"])
        self.assertEqual(b["metrics"]["paired_n"],36)
        self.assertIsNone(b["metrics"]["raw_brier"])
        self.assertIsNone(b["metrics"]["candidates"][0]["nonevent_delta_brier"])
        self.assertIn("15",c["answer_vi"])
        self.assertEqual(c["metrics"]["candidates"][-1]["ties"],30)
        self.assertEqual(c["metrics"]["candidates"][-1]["delta_brier_from_reported_scores"],0)
        self.assertAlmostEqual(c["metrics"]["candidates"][1]["delta_brier_from_reported_scores"],.0076336252)
        self.assertIsNone(result["probability"])
        for k in ("probability_issued","job_created","default_changed","formal_gate_advanced"):
            self.assertIs(result[k],False)

    def test_same_cli_gui_projection_no_job(self):
        expected=ev.read_calibration_abstention_summary(MANIFEST,PIN,TABLE)
        out=io.StringIO()
        with redirect_stdout(out),patch.object(console,"ask_shared") as dispatch:
            console.main(args()+["--ape2-cli"]);dispatch.assert_not_called()
        self.assertEqual(json.loads(out.getvalue()),expected)
        with patch.object(console,"historical_bundle_gui") as gui,patch.object(console,"ask_shared") as dispatch:
            console.main(args());gui.assert_called_once_with(expected);dispatch.assert_not_called()
        with patch("tkinter.Tk"),patch("tkinter.Text") as text,patch("tkinter.ttk.Frame"),patch("tkinter.ttk.Label"),patch("tkinter.ttk.Scrollbar"),patch("tkinter.ttk.Button") as button:
            console.historical_bundle_gui(expected)
            text.return_value.configure.assert_any_call(state="disabled")
            button.assert_not_called()

    def test_resealed_forgeries_rejected(self):
        mutations=[
            lambda r:r["rows"][0]["metrics"].update(raw_brier=.2),
            lambda r:r["rows"][1]["metrics"].update(selected="S"),
            lambda r:r["rows"][1]["metrics"]["candidates"][0].update(nonevent_delta_brier=0),
            lambda r:r["rows"][2]["metrics"]["candidates"][-1].update(ties=29),
            lambda r:r["rows"][2]["metrics"]["candidates"][1].update(station_adverse=[47412]),
            lambda r:r["rows"][0]["source"].update(url="https://example.org/forged"),
            lambda r:r["rows"][2]["source"].update(receipt_at="2027-01-02T05:00:00Z"),
            lambda r:r["rows"][0]["metrics"]["candidates"][0].update(delta_brier=+.00808615),
            lambda r:r["rows"][2]["metrics"]["candidates"][1].update(nll=float("inf")),
            lambda r:r.update(scope="PROTECTED"),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                z=actual();mutate(z)
                # canonical fingerprint rejects nonfinite itself; other tampering is re-sealed.
                try:
                    for row in z["rows"]:reseal(row)
                except (ValueError,TypeError):
                    continue
                with self.assertRaises(ValueError):ev.project_calibration_abstention_summary(z)

    def test_duplicate_and_reversed_stage(self):
        z=actual();z["rows"][1]=copy.deepcopy(z["rows"][0])
        with self.assertRaises(ValueError):ev.project_calibration_abstention_summary(z)
        z=actual();z["rows"][1:]=reversed(z["rows"][1:])
        with self.assertRaises(ValueError):ev.project_calibration_abstention_summary(z)

    def test_arithmetic_count_nonfinite_contract(self):
        m=actual()["rows"][0]["metrics"];c=copy.deepcopy(m["candidates"][0])
        for k,v in (("delta_brier",.00808615),("better",27),("nll",float("inf")),
                    ("ci_brier",[.2,-.2]),("ci_nll",[None,.2]),("station_adverse",[47412])):
            with self.subTest(field=k):
                bad={**c,k:v}
                with self.assertRaises(ValueError):ev._abstention_candidate(bad,m)
        self.assertIsNone(ev._abstention_delta(None,None,.2))

    def test_manifest_and_mode_exclusivity(self):
        for extra in (["--mode","baseline"],["--data-dir","unused"],["--job-dir","unused"],
                      ["--ape3-intelligence-summary"],["--ape2-pin",PIN]):
            with self.subTest(extra=extra),redirect_stderr(io.StringIO()),patch.object(console,"ask_shared") as dispatch,patch.object(ev,"read_calibration_abstention_summary") as reader:
                with self.assertRaises(SystemExit):console.main(args()+extra)
                reader.assert_not_called();dispatch.assert_not_called()
        with tempfile.TemporaryDirectory() as d:
            t=Path(d)/"table.json";t.write_bytes(TABLE.read_bytes()+b" ")
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(MANIFEST,PIN,t)
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(MANIFEST,"0"*64,TABLE)
            z=actual();z["rows"][1]["metrics"]["selected"]="S";reseal(z["rows"][1]);t.write_text(json.dumps(z))
            m=Path(d)/"manifest.json";m.write_text(json.dumps({"schema":ev.CALIBRATION_ABSTENTION_MANIFEST,"table_bytes":t.stat().st_size,"table_sha256":hashlib.sha256(t.read_bytes()).hexdigest()}))
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(m,hashlib.sha256(m.read_bytes()).hexdigest(),t)
