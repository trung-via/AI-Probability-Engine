"""Synthetic contract tests; no archived real rows or hidden labels."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from ape.core import fingerprint, canonical_json
from ape.research_evidence_v2 import (LABEL_VIEW_SCHEMA, LABEL_VIEW_MANIFEST,
    project_release_label_sensitivity_view, read_release_label_sensitivity_view)
from ape.research_console_v2 import main, historical_bundle_gui, historical_bundle_text


def fixture():
    source_pin="a"*64
    rows=[]
    for month, first, third, late in ((1,1,0,1),(2,0,0,1)):
        rows.append({"target_month":f"2020-{month:02}","origin_month":f"{2019 if month==1 else 2020}-{12 if month==1 else 1:02}",
                     "p":{"baseline":.25,"candidate":.75},"labels":{
                         "FIRST_SCHEDULED":{"vintage_month":f"2020-{month+1:02}","y":first},
                         "THIRD_SCHEDULED":{"vintage_month":f"2020-{month+3:02}","y":third},
                         "FIXED_VINTAGE":{"vintage_month":"2021-01","y":late}}})
    return {"schema":LABEL_VIEW_SCHEMA,"scope":"HISTORICAL_RESEARCH_ONLY","as_of":"2022-01-01T00:00:00Z",
            "cohort":{"source_rows_sha256":source_pin,"event_definition":"synthetic binary event",
                      "primary_release":"FIRST_SCHEDULED","alternate_releases":{
                          "THIRD_SCHEDULED":"THIRD_SCHEDULED","FIXED_VINTAGE":"2021-01"},"rows":rows},
            "source_receipts":[{"lane":"SYNTHETIC_TEST","artifact_sha256":source_pin,"description":"test fixture only"}]}


class LabelSensitivityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def seal(self, body, cohort_pin=None):
        raw=canonical_json(body).encode()
        table=self.root/"table.json"; table.write_bytes(raw)
        m=canonical_json({"schema":LABEL_VIEW_MANIFEST,"table_sha256":sha256(raw).hexdigest(),"table_bytes":len(raw)}).encode()
        manifest=self.root/"manifest.json";manifest.write_bytes(m)
        pin=sha256(m).hexdigest()
        return (manifest,pin,table,cohort_pin or fingerprint(body["cohort"]))

    def args(self, sealed):
        m,p,t,c=sealed
        return ["--ape2-manifest",str(m),"--ape2-pin",p,"--ape2-table",str(t),
                "--ape2-label-sensitivity","--ape2-cohort-pin",c,"--ape2-cli"]

    def refused(self,args):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            main(args)
        self.assertEqual(cm.exception.code,2)

    def test_exact_scores_attribution_readback_and_gui(self):
        b=fixture(); sealed=self.seal(b); result=read_release_label_sensitivity_view(*sealed)
        scores=result["scores"]
        self.assertEqual([scores[k]["paired_gap_candidate_minus_baseline"] for k in scores],[0,.5,-.5])
        self.assertEqual([scores[k]["paired_gap_shift_from_primary"] for k in scores],[0,.5,-.5])
        self.assertEqual(scores["THIRD_SCHEDULED"]["flip_attribution"],[{"target_month":"2020-01","gap_shift":1.0}])
        self.assertEqual(scores["FIXED_VINTAGE"]["flip_attribution"],[{"target_month":"2020-02","gap_shift":-1.0}])
        self.assertIsNone(result["probability"])
        for key in ("probability_issued","job_created","formal_gate_advanced","default_changed"):
            self.assertIs(result[key],False)
        before={p.name:p.read_bytes() for p in self.root.iterdir()}
        with redirect_stdout(io.StringIO()) as out:main(self.args(sealed))
        self.assertEqual(out.getvalue(),historical_bundle_text(result)+"\n")
        with patch("ape.research_console_v2.historical_bundle_gui") as gui:main(self.args(sealed)[:-1])
        gui.assert_called_once_with(result)
        tk=MagicMock();tk.ttk=MagicMock()
        with patch.dict(sys.modules,{"tkinter":tk,"tkinter.ttk":tk.ttk}):historical_bundle_gui(result)
        tk.Text.return_value.insert.assert_called_once_with("1.0",historical_bundle_text(result))
        tk.Text.return_value.configure.assert_any_call(state="disabled")
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_resealed_cohort_tampering_refused_with_original_independent_pin(self):
        base=fixture();pin=fingerprint(base["cohort"])
        for change in (lambda b:b["cohort"]["rows"][0]["p"].update(candidate=.1),
                       lambda b:b["cohort"]["rows"][0]["labels"]["FIRST_SCHEDULED"].update(y=0),
                       lambda b:b["cohort"]["rows"].pop(),
                       lambda b:b["cohort"]["rows"].reverse(),
                       lambda b:b["cohort"].update(event_definition="changed")):
            b=deepcopy(base);change(b);sealed=self.seal(b,pin)
            with self.assertRaisesRegex(ValueError,"cohort pin mismatch"):read_release_label_sensitivity_view(*sealed)
            self.refused(self.args(sealed))

    def test_semantic_negative_controls_even_with_resealed_pins(self):
        for change in (lambda b:b.update(scope="SYNTHETIC_FIXTURE"),
                       lambda b:b.update(probability_issued=True),
                       lambda b:b.update(as_of="2999-01-01T00:00:00Z"),
                       lambda b:b["cohort"].pop("primary_release"),
                       lambda b:b["cohort"].update(primary_release="FIXED_VINTAGE"),
                       lambda b:b["cohort"]["rows"].append(b["cohort"]["rows"][0]),
                       lambda b:b["cohort"]["rows"].reverse(),
                       lambda b:b["cohort"]["rows"][0].update(origin_month="2020-01"),
                       lambda b:b["cohort"]["rows"][0]["p"].update(candidate=True),
                       lambda b:b["cohort"]["rows"][0]["labels"].pop("THIRD_SCHEDULED"),
                       lambda b:b["cohort"]["rows"][0]["labels"]["THIRD_SCHEDULED"].update(y=None),
                       lambda b:b["cohort"]["rows"][0]["labels"]["THIRD_SCHEDULED"].update(p=.9),
                       lambda b:b["cohort"]["rows"][0]["labels"]["THIRD_SCHEDULED"].update(published_at="2020-04-01T00:00:00Z"),
                       lambda b:b["cohort"]["rows"][0]["labels"]["THIRD_SCHEDULED"].update(vintage_month="2020-03"),
                       lambda b:b["cohort"]["alternate_releases"].update(FIXED_VINTAGE="2023-01"),
                       lambda b:b["source_receipts"][0].update(artifact_sha256="b"*64)):
            b=fixture();change(b);sealed=self.seal(b)
            with self.assertRaises(ValueError):read_release_label_sensitivity_view(*sealed)
            self.refused(self.args(sealed))

    def test_wrong_pins_and_cross_mode_refused(self):
        sealed=self.seal(fixture()); args=self.args(sealed)
        for conflict in (["--ape2-version-only"],["--job-dir",str(self.root/"jobs")],["--question","x"],
                         ["--bundle-cli"],["--result-out",str(self.root/"result.json")],["--mode","research"]):
            self.refused(args+conflict)
        self.refused(args[:6]+["--ape2-label-sensitivity","--ape2-cli"])
        self.refused(args[:6]+["--ape2-cohort-pin",sealed[3],"--ape2-cli"])
        self.refused(args[:6]+["--ape2-cli"])
        self.refused(self.args((sealed[0],"f"*64,sealed[2],sealed[3])))
        self.refused(self.args((sealed[0],sealed[1],sealed[2],"f"*64)))
        sealed[2].write_bytes(sealed[2].read_bytes()+b" ")
        self.refused(args)


if __name__=="__main__":
    unittest.main()
