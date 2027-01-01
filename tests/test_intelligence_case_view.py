
"""Explicit synthetic fixtures for read-only Intelligence3 Console projection."""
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


def seal(row):
    return {**{k:v for k,v in row.items() if k!="row_sha256"},
            "row_sha256":fingerprint({k:v for k,v in row.items() if k!="row_sha256"})}


def not_run(p=None):
    return dict(status="NOT_RUN", probability=p, donors=[], reason="FIXTURE_NO_DONOR",
                latency_ms=None, evidence_sha256=None)


def fixture():
    t="2024-07-01T00:00:00Z"
    base=dict(case_id="fixture-adverse",event_id="fixture-e1",domain="fixture-domain",split="FIXTURE",
              source_ref="urn:synthetic:fixture",source_sha256=fingerprint("source-fixture"),
              model_id="fixture-model",model_sha256=fingerprint("model-fixture"),receipt_sha256=fingerprint("receipt-fixture"),
              issue=t,cutoff=t,target_start="2024-07-02T00:00:00Z",target_end="2024-07-02T06:00:00Z",
              fit_cutoff=t,fold=1,latency_ms=None,p_raw=.1,p_model=.2,reason="Synthetic check, not a prediction",
              fallback=None,y=0,label_available_at="2024-07-02T07:00:00Z",label_sha256=fingerprint("label-fixture"),
              memory={"C":not_run(.2),"D":not_run(.2)},point_interval=None)
    donor=dict(donor_id="fixture-donor1",event_id="fixture-earlier",domain="fixture-domain",
               split="FIXTURE",source_sha256=fingerprint("source-donor-fixture"),
               receipt_sha256=fingerprint("receipt-donor-fixture"),
               target_start="2024-06-29T00:00:00Z",target_end="2024-06-29T06:00:00Z",
               available_at="2024-06-29T07:00:00Z")
    base["memory"]["C"]=dict(status="APPLIED",probability=.15,donors=[donor],reason="FIXTURE_DONOR",
                             latency_ms=None,evidence_sha256=fingerprint("fixture-memory"))
    unknown={**copy.deepcopy(base),"case_id":"fixture-unknown","event_id":"fixture-e2",
             "p_raw":None,"p_model":None,"fallback":"FIXTURE_MISSING_FORECAST",
             "source_ref":None,"source_sha256":None,"model_sha256":None,"fit_cutoff":None,
             "y":None,"label_available_at":None,"label_sha256":None,
             "memory":{"C":not_run(),"D":not_run()}}
    no_donor={**copy.deepcopy(base),"case_id":"fixture-no-donor","event_id":"fixture-e3",
              "p_raw":.4,"p_model":.3,"memory":{"C":not_run(.3),"D":not_run(.3)}}
    return dict(schema=ev.INTELLIGENCE_CASE_SCHEMA,scope="SYNTHETIC_FIXTURE",as_of="2024-08-01T00:00:00Z",
                cohort_sha256=fingerprint("fixture-cohort"),display_scope="COMPLETE",rows=[seal(x) for x in (base,unknown,no_donor)],
                score_uncertainty=[])


def write_fixture(d, body=None):
    body=fixture() if body is None else body
    table=d/"table.json";manifest=d/"manifest.json"
    raw=json.dumps(body,ensure_ascii=False,sort_keys=True,indent=2).encode("utf-8")
    table.write_bytes(raw)
    m=json.dumps(dict(schema=ev.INTELLIGENCE_CASE_MANIFEST,table_sha256=hashlib.sha256(raw).hexdigest(),
                      table_bytes=len(raw)),sort_keys=True).encode()
    manifest.write_bytes(m)
    return manifest,hashlib.sha256(m).hexdigest(),table


class IntelligenceCaseViewTests(unittest.TestCase):
    def test_three_case_projection(self):
        x=ev.project_intelligence_case_view(fixture());a,b,c=x["rows"]
        self.assertIn("GIẢ LẬP",x["scope_vi"])
        self.assertTrue(a["adverse"])
        self.assertAlmostEqual(a["brier_delta_B_minus_A"],.03)
        self.assertAlmostEqual(a["memory"]["C"]["brier_delta_vs_B"],-.0175)
        self.assertEqual(b["status"],"UNKNOWN")
        self.assertIsNone(b["p_before"]);self.assertIsNone(b["adverse"])
        self.assertEqual(c["memory"]["C"]["status"],"NOT_RUN")
        self.assertEqual(c["memory"]["C"]["probability"],c["p_after"])
        self.assertIsNone(c["memory"]["C"]["brier_delta_vs_B"])
        self.assertIsNone(c["memory"]["D"]["prediction_changed"])
        self.assertIsNone(a["point_interval"])
        self.assertFalse(any(x[k] for k in ("probability_issued","job_created","default_changed","formal_gate_advanced")))

    def test_unknown_label_keeps_historical_probabilities(self):
        b=fixture();r=b["rows"][0]
        r["y"]=r["label_available_at"]=None
        b["rows"][0]=seal(r)
        x=ev.project_intelligence_case_view(b)["rows"][0]
        self.assertEqual(x["status"],"UNKNOWN_LABEL")
        self.assertEqual(x["p_before"],.1);self.assertEqual(x["p_after"],.2)
        self.assertIsNone(x["adverse"]);self.assertIsNone(x["brier_delta_B_minus_A"])
        self.assertIsNone(x["memory"]["C"]["brier_delta_vs_B"])

    def test_semantic_rejections_even_when_resealed(self):
        def reject(change):
            b=fixture();r=b["rows"][0];change(b,r);b["rows"][0]=seal(r)
            with self.assertRaises(ValueError):ev.project_intelligence_case_view(b)
        reject(lambda b,r:b.update(scope="HELD2025"))
        reject(lambda b,r:r.update(split="HELD"))
        reject(lambda b,r:r.update(p_raw=1.1))
        reject(lambda b,r:r.update(p_raw=True))
        reject(lambda b,r:r.update(model_sha256=None))
        reject(lambda b,r:r.update(source_sha256=None))
        reject(lambda b,r:r.update(fit_cutoff="2024-07-03T00:00:00Z"))
        reject(lambda b,r:r.update(issue="2024-06-30T00:00:00Z"))
        reject(lambda b,r:r.update(label_available_at="2024-07-02T05:59:00Z"))
        reject(lambda b,r:r.update(label_available_at="2024-09-01T00:00:00Z"))
        reject(lambda b,r:r.update(fallback="BAD_FALLBACK"))
        reject(lambda b,r:r["memory"]["C"].update(donors=[]))
        reject(lambda b,r:r["memory"]["C"].update(evidence_sha256=None))
        reject(lambda b,r:r["memory"]["C"]["donors"][0].update(
            available_at="2024-07-01T00:00:00Z"))
        reject(lambda b,r:r["memory"]["C"]["donors"][0].update(
            target_end="2024-07-02T01:00:00Z",available_at="2024-07-02T02:00:00Z"))
        reject(lambda b,r:r["memory"]["C"]["donors"][0].update(domain="wrong"))
        reject(lambda b,r:r["memory"]["C"]["donors"][0].update(split="HELD"))
        reject(lambda b,r:r["memory"]["C"]["donors"][0].update(event_id=r["event_id"]))
        reject(lambda b,r:r["memory"]["C"]["donors"].append(copy.deepcopy(r["memory"]["C"]["donors"][0])))
        reject(lambda b,r:r["memory"]["D"].update(probability=.3))
        reject(lambda b,r:r.update(point_interval={"lower":.5,"upper":.6,"method":"fixture","receipt_sha256":fingerprint("ci")}))
        reject(lambda b,r:b["rows"].append(copy.deepcopy(r)))
        def alias(b,r):
            other=copy.deepcopy(r);other.update(case_id="different-case",cutoff="2024-07-01T07:00:00+07:00")
            b["rows"].append(seal(other))
        reject(alias)
        def fake_zero(b,r):
            b["score_uncertainty"]=[dict(model_id=r["model_id"],comparison="D-B",status="NOT_RUN",
                paired_n=3,delta_brier=0,ci_lower=0,ci_upper=0,method="fake zero",receipt_sha256=fingerprint("fake"))]
        reject(fake_zero)

    def test_score_interval_separate_from_case(self):
        b=fixture();b["score_uncertainty"]=[
            dict(model_id="fixture-model",comparison="B-A",status="MEASURED_EXPLORATORY",
                 paired_n=2,delta_brier=-.02,ci_lower=-.04,ci_upper=.08,
                 method="SYNTHETIC_FIXTURE interval",receipt_sha256=fingerprint("fixture-score")),
            dict(model_id="fixture-model",comparison="D-B",status="NOT_RUN",paired_n=None,delta_brier=None,
                 ci_lower=None,ci_upper=None,method=None,receipt_sha256=fingerprint("fixture-donor"))]
        x=ev.project_intelligence_case_view(b)
        self.assertIsNone(x["rows"][0]["point_interval"])
        self.assertEqual(x["score_uncertainty"][0]["ci_lower"],-.04)
        self.assertIsNone(x["score_uncertainty"][1]["delta_brier"])

    def test_aggregate_cannot_contradict_displayed_memory_even_if_resealed(self):
        b=fixture(); c=dict(model_id="fixture-model",comparison="C-B",status="NOT_RUN",
             paired_n=None,delta_brier=None,ci_lower=None,ci_upper=None,method=None,receipt_sha256=fingerprint("s"))
        for scope in ("COMPLETE","EXCERPT"):
            b["display_scope"]=scope;b["score_uncertainty"]=[c]
            with self.assertRaisesRegex(ValueError,"NOT_RUN contradicts"):ev.project_intelligence_case_view(b)
        d=dict(model_id="fixture-model",comparison="D-B",status="MEASURED_EXPLORATORY",
             paired_n=2,delta_brier=0,ci_lower=0,ci_upper=0,method="fake",receipt_sha256=fingerprint("s"))
        for scope in ("COMPLETE","EXCERPT"):
            b["display_scope"]=scope;b["score_uncertainty"]=[d]
            with self.assertRaisesRegex(ValueError,"no measured branch"):ev.project_intelligence_case_view(b)
        b["score_uncertainty"]=[{**d,"paired_n":1}]
        with self.assertRaisesRegex(ValueError,"case count"):ev.project_intelligence_case_view(b)
        b["score_uncertainty"]=[{**d,"comparison":"B-A","delta_brier":0}]
        with self.assertRaisesRegex(ValueError,"covered score delta"):ev.project_intelligence_case_view(b)
        # An actual excerpt may omit applied cases. The aggregate remains
        # caller-bound and cannot be recomputed from fewer than paired_n rows.
        b["score_uncertainty"]=[{**d,"paired_n":852,"ci_lower":-.001,"ci_upper":.002}]
        x=ev.project_intelligence_case_view(b);self.assertEqual(x["display_scope"],"EXCERPT")
        self.assertEqual(x["score_uncertainty"][0]["paired_n"],852)
        b["display_scope"]="COMPLETE"
        with self.assertRaisesRegex(ValueError,"complete display score count"):ev.project_intelligence_case_view(b)
        b["score_uncertainty"]=[{**d,"comparison":"C-B","delta_brier":(-.0175)/2,
                                  "ci_lower":-.03,"ci_upper":.02}]
        x=ev.project_intelligence_case_view(b);self.assertEqual(x["display_scope"],"COMPLETE")

    def test_byte_pins_missing_and_duplicate_json(self):
        with tempfile.TemporaryDirectory() as s:
            m,p,t=write_fixture(Path(s))
            x=ev.read_intelligence_case_view(m,p,t)
            self.assertEqual(x["manifest_sha256"],p)
            raw=t.read_bytes();t.write_bytes(raw+b" ")
            with self.assertRaisesRegex(ValueError,"SHA/size"):ev.read_intelligence_case_view(m,p,t)
            t.write_bytes(raw);original=m.read_bytes();m.write_bytes(original+b" ")
            with self.assertRaisesRegex(ValueError,"manifest SHA"):ev.read_intelligence_case_view(m,p,t)
            m.write_bytes(original);t.unlink()
            with self.assertRaises(OSError):ev.read_intelligence_case_view(m,p,t)
            raw=b'{"schema":"APE.IntelligenceCaseView.v1","schema":"duplicate"}'
            t.write_bytes(raw)
            v=json.dumps(dict(schema=ev.INTELLIGENCE_CASE_MANIFEST,table_sha256=hashlib.sha256(raw).hexdigest(),
                              table_bytes=len(raw))).encode()
            m.write_bytes(v)
            with self.assertRaisesRegex(ValueError,"duplicate JSON"):ev.read_intelligence_case_view(m,hashlib.sha256(v).hexdigest(),t)

    def test_cli_tk_shared_projection_and_read_only_flags(self):
        with tempfile.TemporaryDirectory() as s:
            m,p,t=write_fixture(Path(s))
            args=["--ape2-intelligence-case","--ape2-manifest",str(m),"--ape2-pin",p,"--ape2-table",str(t)]
            out=io.StringIO()
            with redirect_stdout(out),patch.object(console,"ask_shared") as dispatch:
                console.main(args+["--ape2-cli"]);dispatch.assert_not_called()
            actual=json.loads(out.getvalue())
            with patch.object(console,"historical_bundle_gui") as gui,patch.object(console,"ask_shared") as dispatch:
                console.main(args);dispatch.assert_not_called();self.assertEqual(gui.call_args.args[0],actual)
            with patch("tkinter.Tk"),patch("tkinter.Text") as body,patch("tkinter.ttk.Frame"),patch("tkinter.ttk.Label"),patch("tkinter.ttk.Scrollbar"),patch("tkinter.ttk.Button") as button:
                console.historical_bundle_gui(actual)
                self.assertEqual(json.loads(body.return_value.insert.call_args.args[1]),actual)
                self.assertEqual(body.return_value.configure.call_args.kwargs["state"],"disabled")
                button.assert_not_called()
            for extra in (["--mode","baseline"],["--read-only"],["--question","x"],["--data-dir",s],
                          ["--result-out",s+"/new.json"],["--ape2-pin",p],["--bundle-cli"]):
                with self.subTest(extra=extra),redirect_stderr(io.StringIO()),patch.object(ev,"read_intelligence_case_view") as reader,patch.object(console,"ask_shared") as dispatch:
                    with self.assertRaises(SystemExit):console.main(args+extra)
                    reader.assert_not_called();dispatch.assert_not_called()
            self.assertFalse((Path(s)/"new.json").exists())


if __name__=="__main__":
    unittest.main()

def fixture31():
    old=fixture()
    out=[]
    for i,c in enumerate(old["rows"]):
        # B fallback, raw zero, and missing are distinct.
        if i==2:
            c=seal({**c,"p_raw":0.0,"p_model":0.0,"fallback":"SYNTHETIC_RAW_FALLBACK",
                    "fit_cutoff":None,"model_sha256":None,"memory":{"C":not_run(0.0),"D":not_run(0.0)}})
        nr=dict(status="NOT_RUN",probability=None,reason="SYNTHETIC_NOT_RUN",receipt_sha256=None)
        router=dict(status="NOT_RUN",selected=None,probability=None,reason="SYNTHETIC_NOT_RUN",receipt_sha256=None)
        e=copy.deepcopy(nr);f=copy.deepcopy(nr);a=None
        if i==0:
            e=dict(status="HISTORICAL",probability=.1,reason="SYNTHETIC_E",receipt_sha256=fingerprint("e"))
            f=dict(status="HISTORICAL",probability=.15,reason="SYNTHETIC_F",receipt_sha256=fingerprint("f"))
            a=dict(value=.5,fit_cutoff=c["cutoff"],support_n=10,reason="fixture",receipt_sha256=fingerprint("a"))
            router=dict(status="HISTORICAL_REPLAY",selected="F",probability=.15,reason="SYNTHETIC_REPLAY",receipt_sha256=fingerprint("router"))
        elif i==2:
            router=dict(status="FALLBACK_RAW",selected="A",probability=0.0,reason="SYNTHETIC_RAW_FALLBACK",receipt_sha256=fingerprint("fallback"))
        out.append(seal(dict(case=c,source_vintage="2024-07-01" if i!=1 else None,
                             source_available_at=c["cutoff"] if i!=1 else None,E=e,F=f,alpha=a,router=router)))
    scores=[dict(comparison="B-A",status="MEASURED_EXPLORATORY",requested_n=3,paired_n=1,
                 delta_brier=.03,ci_lower=-.02,ci_upper=.05,method="SYNTHETIC interval",receipt_sha256=fingerprint("metric")),
            dict(comparison="D-B",status="NOT_RUN",requested_n=3,paired_n=None,delta_brier=None,ci_lower=None,ci_upper=None,method=None,receipt_sha256=None)]
    return {**{k:old[k] for k in ("scope","as_of","cohort_sha256","display_scope")},
            "schema":ev.INTELLIGENCE31_SCHEMA,"task":dict(task_id="fixture",family="fixture-family",
             event_definition="Synthetic binary event",source_version="Synthetic",availability_basis="Synthetic"),
            "rows":out,"scores":scores}


def write_fixture31(d, body=None):
    body=fixture31() if body is None else body
    table=d/"table.json";manifest=d/"manifest.json"
    raw=json.dumps(body,ensure_ascii=False,sort_keys=True,indent=2).encode("utf-8")
    table.write_bytes(raw)
    m=json.dumps(dict(schema=ev.INTELLIGENCE31_MANIFEST,table_sha256=hashlib.sha256(raw).hexdigest(),
                      table_bytes=len(raw)),sort_keys=True).encode()
    manifest.write_bytes(m)
    return manifest,hashlib.sha256(m).hexdigest(),table


class Intelligence31CaseTests(unittest.TestCase):
    def test_v3_unknown_zero_fallback_and_donor(self):
        x=ev.project_intelligence31_case_view(fixture31());a,b,c=x["rows"]
        self.assertEqual(a["historical_final_probability"],.15)
        self.assertEqual(a["alpha"]["value"],.5)
        self.assertEqual(a["case"]["memory"]["C"]["donors"][0]["donor_id"],"fixture-donor1")
        self.assertIsNone(b["historical_final_probability"]);self.assertIsNone(b["alpha"])
        self.assertIsNone(b["candidates"]["A"]["probability"])
        self.assertEqual(c["historical_final_probability"],0.0)
        self.assertEqual(c["candidates"]["B"]["fallback_probability"],0.0)
        self.assertIsNone(c["candidates"]["B"]["probability"])
        self.assertEqual(x["scores"][0]["coverage"],1/3)
        self.assertIsNone(x["scores"][1]["coverage"])
        self.assertFalse(any(x[k] for k in ("probability_issued","job_created","default_changed","formal_gate_advanced")))

    def test_v3_semantic_mutations_resealed(self):
        def reject(mut,i=0):
            body=fixture31();r=body["rows"][i];mut(body,r)
            r["case"]=seal(r["case"]);body["rows"][i]=seal(r)
            with self.assertRaises(ValueError):ev.project_intelligence31_case_view(body)
        reject(lambda b,r:b.update(scope="HELD2025"))
        reject(lambda b,r:r.update(source_available_at="2024-07-02T00:00:00Z"))
        reject(lambda b,r:r["F"].update(probability=.16))
        reject(lambda b,r:r["E"].update(probability=.2))
        reject(lambda b,r:r["alpha"].update(support_n=0))
        reject(lambda b,r:r["alpha"].update(fit_cutoff="2024-07-02T00:00:00Z"))
        reject(lambda b,r:r["router"].update(probability=.16))
        reject(lambda b,r:r["router"].update(selected="E"))
        reject(lambda b,r:r["router"].update(probability=0.0),1)
        reject(lambda b,r:r["router"].update(probability=None),2)
        reject(lambda b,r:r["case"]["memory"]["C"]["donors"][0].update(available_at=r["case"]["cutoff"]))
        reject(lambda b,r:r["E"].update(probability=0.0),1)
        reject(lambda b,r:b["scores"][0].update(paired_n=3))
        reject(lambda b,r:b["scores"][0].update(delta_brier=0))
        reject(lambda b,r:b["scores"][1].update(delta_brier=0))
        reject(lambda b,r:b["rows"].append(copy.deepcopy(r)))

    def test_v3_endpoint_e_exact_fixed_b_or_raw_fallback(self):
        def endpoint_case(idx, probability):
            b=fixture31();r=b["rows"][idx];c=r["case"]
            if idx==0:
                c["p_raw"]=0.0
                # Remove F/its decision so this tests only E endpoint semantics.
                r["F"].update(status="NOT_RUN",probability=None,receipt_sha256=None)
                r["alpha"]=None
            r["E"]=dict(status="HISTORICAL",probability=probability,reason="SYNTHETIC_E",
                        receipt_sha256=fingerprint("endpoint-e"))
            r["router"]=dict(status="HISTORICAL_REPLAY",selected="E",probability=probability,
                        reason="SYNTHETIC_E_REPLAY",receipt_sha256=fingerprint("endpoint-router"))
            r["case"]=seal(c);b["rows"][idx]=seal(r)
            # Remove old summary when paired values change; recompute below when needed.
            b["scores"]=[]
            return b
        for idx in (0,2):
            with self.subTest(idx=idx):
                bad=endpoint_case(idx,.9)
                with self.assertRaises(ValueError):ev.project_intelligence31_case_view(bad)
                with tempfile.TemporaryDirectory() as tmp:
                    m,p,t=write_fixture31(Path(tmp),bad)
                    with self.assertRaises(ValueError):ev.read_intelligence31_case_view(m,p,t)
                    args=["--ape3-intelligence-case","--ape2-manifest",str(m),"--ape2-pin",p,"--ape2-table",str(t)]
                    with redirect_stderr(io.StringIO()),patch.object(console,"historical_bundle_gui") as gui,self.assertRaises(SystemExit):
                        console.main(args)
                    gui.assert_not_called()
        a=ev.project_intelligence31_case_view(endpoint_case(0,.2))["rows"][0]
        self.assertEqual(a["candidates"]["E"]["probability"],.2)
        self.assertEqual(a["historical_final_probability"],.2)
        c=ev.project_intelligence31_case_view(endpoint_case(2,0.0))["rows"][2]
        self.assertEqual(c["candidates"]["E"]["probability"],0.0)
        self.assertEqual(c["historical_final_probability"],0.0)
        self.assertIsNone(c["case"]["brier_delta_B_minus_A"])
        self.assertIsNone(c["case"]["adverse"])
        self.assertIsNone(c["candidate_brier_delta_vs_A"]["B"])
        miss=fixture31()
        self.assertIsNone(ev.project_intelligence31_case_view(miss)["rows"][1]["candidates"]["E"]["probability"])
        # Bad E cannot be rescued by a matching-but-fabricated aggregate or router replay.
        wrong=endpoint_case(0,.9)
        wrong["scores"]=[dict(comparison="E-A",status="MEASURED_EXPLORATORY",requested_n=3,
             paired_n=1,delta_brier=.81,ci_lower=None,ci_upper=None,method=None,receipt_sha256=fingerprint("bad-e-score"))]
        with self.assertRaises(ValueError):ev.project_intelligence31_case_view(wrong)

    def test_v3_api_cli_gui_same_projection_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            m,p,t=write_fixture31(Path(tmp));result=ev.read_intelligence31_case_view(m,p,t)
            args=["--ape3-intelligence-case","--ape2-manifest",str(m),"--ape2-pin",p,"--ape2-table",str(t)]
            stream=io.StringIO()
            with redirect_stdout(stream):console.main(args+["--ape2-cli"])
            self.assertEqual(json.loads(stream.getvalue()),result)
            with patch.object(console,"historical_bundle_gui") as gui:
                console.main(args);gui.assert_called_once_with(result)
            with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):console.main(args+["--mode","baseline"])
            t.write_bytes(t.read_bytes()+b" ")
            with self.assertRaises(ValueError):ev.read_intelligence31_case_view(m,p,t)
            with redirect_stderr(io.StringIO()),patch.object(console,"historical_bundle_gui") as gui,self.assertRaises(SystemExit):
                console.main(args)
            gui.assert_not_called()
