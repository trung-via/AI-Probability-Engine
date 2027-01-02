"""Exact published aggregate v2 pins; no forecast, model, or score execution."""
import copy, hashlib, io, json, tempfile, unittest
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
from ape.core import fingerprint
from ape import research_evidence_v2 as ev, research_console_v2 as console
ROOT=Path(__file__).resolve().parents[1]
TABLE=ROOT/"examples/calibration_abstention_receipts_v2.json"
MANIFEST=ROOT/"examples/calibration_abstention_receipts_v2_manifest.json"
PIN="3512538e0ae6512fd64102754650441aec8a09fe9b04026b695a205bcd0fb645"
OLD_TABLE=ROOT/"examples/calibration_abstention_receipts.json"
OLD_MANIFEST=ROOT/"examples/calibration_abstention_receipts_manifest.json"
OLD_PIN="5cced01b8c9a6b14cdb32532b3d983539f220b7e38b0e3d799207e49bb2cd8c8"
def actual():return json.loads(TABLE.read_text())
def args():return ["--ape3-calibration-abstention","--ape2-manifest",str(MANIFEST),"--ape2-pin",PIN,"--ape2-table",str(TABLE)]
def reseal(row):row["row_sha256"]=fingerprint({k:v for k,v in row.items() if k!="row_sha256"})
class CalibrationAbstentionV2(unittest.TestCase):
    def test_actual_v2_and_exact_v1(self):
        old=ev.read_calibration_abstention_summary(OLD_MANIFEST,OLD_PIN,OLD_TABLE)
        self.assertEqual(old["projection_sha256"],"cd74d23611f235d45e4254688de7e5f260dd3196ee1f20325a3d2b17b4a03858")
        result=ev.read_calibration_abstention_summary(MANIFEST,PIN,TABLE)
        self.assertEqual(result["rows"][:3],old["rows"])
        r=result["rows"][-1];m=r["metrics"];t=r["transport"]["metrics"]
        self.assertEqual((m["paired_n"],m["event_n"],m["non_event_n"],m["unknown_n"]),(41,12,29,0))
        self.assertEqual(m["selected"],"A")
        self.assertEqual(m["candidates"][-1]["ties"],41)
        self.assertAlmostEqual(m["candidates"][0]["delta_brier_from_reported_scores"],.00407619513)
        self.assertIn("2.61%",r["answer_vi"])
        self.assertIn("trước mở TEST",r["answer_vi"])
        self.assertEqual((t["cool_active"],t["warm_active"]),(4,24))
        self.assertAlmostEqual(t["cool_activation_fraction"],1/6)
        self.assertEqual(t["warm_activation_fraction"],1)
        self.assertIn("không phải độ chính xác",r["limitation_vi"])
        self.assertIsNone(t["memory_outcome"])
        for k in ("probability","p_baseline","p_candidate"):self.assertIsNone(result[k])
        for k in ("probability_issued","job_created","default_changed","formal_gate_advanced"):self.assertIs(result[k],False)
    def test_cli_and_gui_same_projection(self):
        expected=ev.read_calibration_abstention_summary(MANIFEST,PIN,TABLE)
        out=io.StringIO()
        with redirect_stdout(out),patch.object(console,"ask_shared") as dispatch:
            console.main(args()+["--ape2-cli"]);dispatch.assert_not_called()
        self.assertEqual(json.loads(out.getvalue()),expected)
        self.assertIn("Vì sao giữ A",out.getvalue())
        with patch.object(console,"historical_bundle_gui") as gui,patch.object(console,"ask_shared") as dispatch:
            console.main(args());gui.assert_called_once_with(expected);dispatch.assert_not_called()
        with patch("tkinter.Tk"),patch("tkinter.Text") as t,patch("tkinter.ttk.Frame"),patch("tkinter.ttk.Label") as label,patch("tkinter.ttk.Scrollbar"),patch("tkinter.ttk.Button") as button:
            console.historical_bundle_gui(expected)
            self.assertTrue(any("8301478088" in c.kwargs.get("text","") for c in label.call_args_list))
            t.return_value.configure.assert_any_call(state="disabled");button.assert_not_called()
    def test_version_order_missing_and_tampered(self):
        mutations=[
            lambda z:z.update(schema=ev.CALIBRATION_ABSTENTION_SCHEMA),
            lambda z:z["rows"].pop(),
            lambda z:z["rows"].insert(0,copy.deepcopy(z["rows"][-1])),
            lambda z:z["rows"].reverse(),
            lambda z:z.update(as_of="2027-01-02T07:09:34Z"),
            lambda z:z["rows"][-1]["metrics"].update(selected="C"),
            lambda z:z["rows"][-1]["metrics"]["candidates"][0].update(event_delta_brier=0),
            lambda z:z["rows"][-1]["transport"]["metrics"].update(memory_outcome="PASS"),
            lambda z:z["rows"][-1]["transport"]["metrics"].update(zero_labels=False),
            lambda z:z["rows"][-1]["transport"]["metrics"].update(active_delta_pp=100),
            lambda z:z["rows"][-1]["transport"]["source"].update(receipt_at="2027-01-02T06:00:00Z"),
            lambda z:z["rows"][-1]["transport"]["source"].update(artifact_sha256="0"*64),
            lambda z:z["rows"][-1].pop("transport"),
            lambda z:z["rows"][-1]["transport"]["metrics"].update(cool_median_iqr_c=float("nan")),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                z=actual();mutate(z)
                try:
                    for r in z["rows"]:reseal(r)
                except (ValueError,TypeError):continue
                with self.assertRaises(ValueError):ev.project_calibration_abstention_summary(z)
    def test_transport_arithmetic_direct(self):
        for k,v in (("cool_active",25),("warm_n",0),("active_delta_pp",-83.33),
                    ("median_iqr_delta_c",.5),("active_ci_pp",[100,58.33]),("zero_score",False),
                    ("memory_outcome",True),("threshold_iqr_c",None)):
            t=copy.deepcopy(actual()["rows"][-1]["transport"]);t["metrics"][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):
                ev._int39_transport_view(t,ev.utc(actual()["as_of"]))
    def test_pinned_envelope_and_mode_isolation(self):
        for extra in (["--mode","baseline"],["--job-dir","unused"],["--data-dir","unused"],["--ape3-intelligence-summary"],["--ape2-pin",PIN]):
            with redirect_stderr(io.StringIO()),patch.object(console,"ask_shared") as dispatch,patch.object(ev,"read_calibration_abstention_summary") as reader:
                with self.assertRaises(SystemExit):console.main(args()+extra)
                reader.assert_not_called();dispatch.assert_not_called()
        with tempfile.TemporaryDirectory() as d:
            t=Path(d)/"table.json";t.write_bytes(TABLE.read_bytes()+b" ")
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(MANIFEST,PIN,t)
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(MANIFEST,"0"*64,TABLE)
            z=actual();z["rows"][-1]["transport"]["metrics"]["zero_labels"]=False;reseal(z["rows"][-1]);t.write_text(json.dumps(z))
            m=Path(d)/"manifest.json";m.write_text(json.dumps({"schema":ev.CALIBRATION_ABSTENTION_MANIFEST,"table_bytes":t.stat().st_size,"table_sha256":hashlib.sha256(t.read_bytes()).hexdigest()}))
            with self.assertRaises(ValueError):ev.read_calibration_abstention_summary(m,hashlib.sha256(m.read_bytes()).hexdigest(),t)
