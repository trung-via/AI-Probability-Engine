import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from ape.research_console_v2 import ConsoleController, result_text, summary_sections, SECTIONS, CYCLE1

class ConsoleTests(unittest.TestCase):
    def wait_result(self,c):
        until=time.monotonic()+3
        all=[]
        while time.monotonic()<until:
            all+=c.drain()
            if any(k in ("RESULT","ERROR") for k,v in all):return all
            time.sleep(.01)
        self.fail("worker never finished")
    def test_same_question_contract_and_duplicate_inflight(self):
        started=threading.Event();release=threading.Event();calls=[]
        def ask(q,d,j,*,run):
            calls.append((q,d,j,run))
            if run:
                started.set();self.assertTrue(release.wait(2))
                return {"status":"BASELINE","answer_vi":"có bằng chứng","job":{"job_id":"same"}}
            return {"status":"RUNNING","job":{"job_id":"same"}}
        c=ConsoleController("data","jobs",ask)
        self.assertTrue(c.submit("   câu hỏi  "))
        self.assertTrue(started.wait(1))
        self.assertFalse(c.submit("câu hỏi"))
        self.assertTrue(c.read_status())
        release.set()
        rows=self.wait_result(c)
        self.assertEqual([v["job"]["job_id"] for k,v in rows if k=="RESULT"],["same"])
        self.assertEqual([x[0] for x in calls],["câu hỏi","câu hỏi"])
        self.assertEqual(sum(x[-1] for x in calls),1)
        self.assertEqual(calls[0][1:3],(Path("data"),Path("jobs")))
    def test_errors_no_retry(self):
        n=[]
        def bad(*args,**kwargs):
            n.append(1);raise RuntimeError("unknown start")
        c=ConsoleController("a","b",bad);c.submit("q")
        self.assertEqual(self.wait_result(c)[-1][0],"ERROR")
        self.assertEqual(n,[1])
        # After error, only an explicit read-only status check is permitted.
        self.assertTrue(c.read_status())
        until=time.monotonic()+2
        while time.monotonic()<until:
            rows=c.drain()
            if rows:break
            time.sleep(.01)
        self.assertEqual(rows[0][0],"STATUS_ERROR")
        self.assertEqual(n,[1,1])
    def test_readonly_summary_and_no_fake_available(self):
        self.assertEqual(len(SECTIONS),6)
        self.assertIn("8125079027",CYCLE1)
        self.assertTrue(all("UNAVAILABLE" in x for x in summary_sections().values()))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"
            p.write_text(json.dumps({"learning":{"text":"<b>actual?</b>","receipts":["R1"]}}),encoding="utf8")
            self.assertIn("<b>actual?</b>",summary_sections(p)["learning"])
            self.assertIn("không tự xác minh",summary_sections(p)["learning"])
            p.write_text('{"learning":{},"learning":{}}',encoding="utf8")
            with self.assertRaises(ValueError):summary_sections(p)
    def test_real_supervisor_read_only_summary(self):
        from ape import research_supervisor_v2 as sup
        from test_research_benchmark_jobs_v1 import technical_fixture
        from ape.research_console_v2 import verified_snapshot, historical_paths
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); q=root/("a"*64+".sqlite")
            item,raw=technical_fixture(root,"binary",["recent","binary_logistic_trend"])
            cp=sup.initialize_technical(q,[item],{"jobs":1,"fits":1000,"seconds":20},raw_paths={item["name"]:raw})
            initial=q.read_bytes()
            self.assertEqual(verified_snapshot(q)["queue_status"],"READY")
            self.assertEqual(q.read_bytes(),initial)
            end=sup.run_next(q,expected_checkpoint_sha256=cp["checkpoint_sha256"])
            self.assertEqual(end["status"],"COMPLETE")
            original=q.read_bytes()
            result=verified_snapshot(q)
            self.assertEqual(result["state"],"VERIFIED_LOCAL_HISTORICAL")
            self.assertEqual(result["checkpoint_sha256"],end["checkpoint_sha256"])
            self.assertEqual(result["receipt_ids"],end["receipts"])
            self.assertEqual(result["sources"][0]["scope"],"SYNTHETIC_FIXTURE")
            self.assertTrue(result["comparisons"])
            self.assertIsNone(result["memory"])
            summary=summary_sections(historical_ledgers=historical_paths(root))
            self.assertIn("UNAVAILABLE - no verified memory receipt",summary["learning"])
            self.assertIn("SYNTHETIC_FIXTURE",summary["data"])
            self.assertIn("COMPLETE",summary["research"])
            malformed=root/"manual.json"; malformed.write_text("{",encoding="utf8")
            mixed=summary_sections(malformed,historical_ledgers=[q])
            self.assertIn("COMPLETE",mixed["research"])
            self.assertIn("MANUAL / UNVERIFIED summary could not be read",mixed["research"])
            empty=summary_sections(malformed,tolerate_manual_errors=True)
            self.assertIn("UNAVAILABLE",empty["research"])
            self.assertEqual(q.read_bytes(),original)
            stale=root/"old.sqlite";stale.write_bytes(original)
            from unittest.mock import patch
            with patch("ape.core.code_fingerprint",return_value="0"*64):
                self.assertEqual(verified_snapshot(stale)["state"],"STALE_CODE_UNVERIFIED")
            self.assertEqual(verified_snapshot(root/"missing.sqlite")["state"],"UNAVAILABLE")
            bad=root/"bad.sqlite";bad.write_bytes(b"not a database")
            self.assertEqual(verified_snapshot(bad)["state"],"UNVERIFIED_ERROR")

    def test_memory_receipt_is_not_a_claim_of_learning(self):
        from test_research_supervisor_v2 import TestV2,fixture
        from ape import research_supervisor_v2 as sup
        from ape.core import fingerprint
        from ape.research_console_v2 import verified_snapshot
        case=TestV2();case.setUp()
        try:
            g2=case.step(case.step(case.init()))
            b,src,raw=fixture(case.root,"B",[g2["hypothesis"]["candidate"]])
            attached=sup.attach_transfer(case.q,b,src,raw_path=raw,
                    freeze_ref="https://github.com/fixture/repo/issues/1#issuecomment-2",
                    freeze_hypothesis_sha256=fingerprint(g2["hypothesis"]),
                    expected_checkpoint_sha256=g2["checkpoint_sha256"])
            end=case.step(case.step(attached))
            self.assertEqual(end["status"],"COMPLETE")
            original=case.q.read_bytes()
            summary=verified_snapshot(case.q)
            self.assertEqual(summary["memory"]["receipt_id"],end["receipts"]["MEMORY"])
            self.assertEqual([x["kind"] for x in summary["research_stages"]], list(sup.JOBS))
            self.assertTrue(all(x["state"]=="EXECUTED" and x["receipt_id"] for x in summary["research_stages"]))
            self.assertEqual(summary["research_stages"][1]["candidate"], end["hypothesis"]["candidate"])
            self.assertEqual(summary["memory"]["scope"],["SYNTHETIC_FIXTURE","SYNTHETIC_FIXTURE"])
            self.assertIn("not causal ablation",summary_sections(historical_ledgers=[case.q])["learning"])
            self.assertEqual(case.q.read_bytes(),original)
        finally:case.tearDown()

    def test_expired_failure_is_redacted_and_export_not_replayed(self):
        from ape import research_supervisor_v2 as sup
        from test_research_benchmark_jobs_v1 import technical_fixture
        from unittest.mock import patch
        from ape.research_console_v2 import verified_snapshot,persist_result
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); q=root/"job.sqlite"
            item,raw=technical_fixture(root,"binary",["recent","binary_logistic_trend"])
            cp=sup.initialize_technical(q,[item],{"jobs":1,"fits":1000,"seconds":20},raw_paths={item["name"]:raw})
            with patch.object(sup,"run_v3",side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    sup.run_next(q,expected_checkpoint_sha256=cp["checkpoint_sha256"])
            start=sup.read_checkpoint(q); token=start["active_job"]["lease"]
            self.assertNotIn(token,result_text(verified_snapshot(q)))
            before_expired=q.read_bytes()
            with patch.object(sup.time,"time_ns",return_value=start["active_job"]["expiry_ns"]+1):
                expired=verified_snapshot(q)
                self.assertEqual(expired["queue_status"],"RUNNING")
                self.assertEqual(expired["active_job"]["derived_lease_status"],"EXPIRED_UNRECONCILED_NO_REPLAY")
                self.assertEqual(q.read_bytes(),before_expired)
                end=sup.resume(q,expected_checkpoint_sha256=start["checkpoint_sha256"])
            before=q.read_bytes()
            info=verified_snapshot(q);txt=result_text(info)
            self.assertNotIn(token,txt)
            self.assertIn("EXPIRED_LEASE_NO_REPLAY",txt)
            self.assertIn("UNKNOWN",txt)
            self.assertEqual(q.read_bytes(),before)
            out=root/"export.json";persist_result({"status":"BASELINE"},out)
            self.assertEqual(json.loads(out.read_bytes()),{"status":"BASELINE"})
            with self.assertRaises(FileExistsError):persist_result({"status":"other"},out)
            self.assertEqual(json.loads(out.read_bytes()),{"status":"BASELINE"})

    def test_exact_mode_and_preview_retained_for_readonly(self):
        calls=[]
        def ask(q,d,j,*,run,mode,preview,freeze_ref):
            calls.append((q,run,mode,preview,freeze_ref))
            return {"status":"WAIT_DATA","job":{"job_id":"distinct"}}
        c=ConsoleController("a","b",ask)
        preview={"question":"q","event":{"threshold":1}}
        self.assertTrue(c.submit("q",mode="research",preview=preview,freeze_ref="ref"))
        preview["event"]["threshold"]=2
        self.wait_result(c);self.assertTrue(c.read_status())
        until=time.monotonic()+2
        while len(calls)<2 and time.monotonic()<until:time.sleep(.01)
        self.assertEqual(calls,[("q",True,"research",{"question":"q","event":{"threshold":1}},"ref"),
                                ("q",False,"research",{"question":"q","event":{"threshold":1}},"ref")])
    def test_explicit_freeze_binding_and_redaction(self):
        from ape.research_console_v2 import freeze_binding
        d={"url":"https://github.com/example/repo/issues/13#issuecomment-1","job_id":"1"*64,
           "checkpoint_sha256":"2"*64,"hypothesis_sha256":"3"*64}
        self.assertEqual(freeze_binding(json.dumps(d)),d)
        for bad in [d["url"],{"url":d["url"]},dict(d,job_id="bad"),dict(d,extra="x")]:
            with self.assertRaises(ValueError):freeze_binding(bad)
        self.assertNotIn("SECRET",result_text({"job":{"checkpoint":{"failures":{"job":{"reason":"SECRET"}}}}}))
    def test_recursive_lease_redaction(self):
        self.assertNotIn("SECRET",result_text({"job":{"checkpoint":{"active_job":{"lease":"SECRET","kind":"TEST"}}}}))
    def test_paired_answer_requires_native_binding_and_null_reason(self):
        from ape.research_console_v2 import validate_paired_display,answer_text
        from ape.core import fingerprint
        from copy import deepcopy
        event={"place":"BER","origin":"2023-01-01","timezone":"UTC","horizon":1}
        pair={"status":"PAIRED","p_baseline":.4,"p_candidate":.6,"reason":None,"event_sha256":fingerprint(event),
              "receipt_id":"r","checkpoint_sha256":"c","source_sha256":"s","cutoff":"2023-01-01T00:00:00+00:00","memory":{"status":"NOT_CALLED"}}
        seal=lambda x:{**{k:v for k,v in x.items() if k!="pair_sha256"},"pair_sha256":fingerprint({k:v for k,v in x.items() if k!="pair_sha256"})}
        pair=seal(pair)
        output={"status":"PAIRED","probability":.4,"event":event,"as_of":"2023-01-01T00:00:00Z","source":{"normalized":{"sha256":"s"}},"job":{"receipt_id":"r","checkpoint":{"checkpoint_sha256":"c","status":"COMPLETE","receipts":{"j":"r"}}},"paired_probability":pair}
        self.assertEqual(validate_paired_display(output),pair)
        self.assertIn("40.0000%",answer_text(output))
        self.assertIn("60.0000%",answer_text(output))
        for bad in [dict(pair,p_candidate=float("nan")),dict(pair,p_candidate=-1),dict(pair,p_baseline=.5),
                    dict(pair,event_sha256="wrong"),dict(pair,receipt_id="wrong"),dict(pair,checkpoint_sha256="wrong"),dict(pair,source_sha256="other")]:
            with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=seal(bad) if not (type(bad["p_candidate"]) is float and bad["p_candidate"]!=bad["p_candidate"]) else bad))
        for cp in [dict(output["job"]["checkpoint"],status="RUNNING"),
                   dict(output["job"]["checkpoint"],receipts={}),
                   dict(output["job"]["checkpoint"],receipts={"j":"other"})]:
            forged=deepcopy(output);forged["job"]["checkpoint"]=cp
            with self.assertRaises(ValueError):validate_paired_display(forged)
        with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=seal(dict(pair,cutoff="2023-01-02T00:00:00Z"))))
        with self.assertRaises(ValueError):validate_paired_display(dict(output,as_of="2023-01-02T00:00:00Z"))
        with self.assertRaises(ValueError):validate_paired_display(dict(output,status="ABSTAIN",paired_probability=seal(dict(pair,status="UNAVAILABLE"))))
        with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=seal(dict(pair,status="UNAVAILABLE"))))
        abstain=seal(dict(pair,status="CANDIDATE_ABSTAIN",p_candidate=None,reason="INSUFFICIENT_CALIBRATION"))
        self.assertIn("p_candidate: null",answer_text(dict(output,status="BASELINE",paired_probability=abstain)))
        pending=deepcopy(output);pending["status"]="BASELINE";pending["job"]["checkpoint"]["status"]="RUNNING";pending["paired_probability"]=abstain
        with self.assertRaises(ValueError):validate_paired_display(pending)
        absent={"status":"ABSTAIN","probability":None,"job":None,"event":None,"paired_probability":seal({"status":"UNAVAILABLE","p_baseline":None,"p_candidate":None,"reason":"MISSING_SOURCE"})}
        self.assertIn("p_candidate: null",answer_text(absent))
        self.assertIn("MISSING_SOURCE",answer_text(absent))
        with self.assertRaises(ValueError):validate_paired_display(dict(absent,paired_probability={"p_baseline":None,"p_candidate":None}))
    def test_research_selection_memory_exact_binding_and_adverse_display(self):
        from ape.research_console_v2 import validate_paired_display,answer_text
        from ape.core import fingerprint
        from copy import deepcopy
        event={"place":"BER","origin":"2023-01-01","timezone":"UTC","aggregation":"daily","horizon":1}
        cutoff="2023-01-01T00:00:00Z"; eid=fingerprint(event)
        family=fingerprint({k:v for k,v in event.items() if k!="origin"})
        seal=lambda obj,key:{**{k:v for k,v in obj.items() if k!=key},key:fingerprint({k:v for k,v in obj.items() if k!=key})}
        models={"empirical":.4,"recent8_raw":.7,"recent8_calibrated":.6,"shrink_recent8":.475,"seasonal_doy_45":.3}
        dev={"empirical":.2,"recent8_raw":.24,"shrink_recent8":.201,"seasonal_doy_45":.195}
        held={"empirical": {"brier":.2},"recent8_raw":{"brier":.25},"recent8_calibrated":{"brier":.3},
              "shrink_recent8":{"brier":.22},"seasonal_doy_45":{"brier":.21}}
        selection=seal({"version":"APE.QuestionResearchSelection.v1","event_id":eid,"source_sha256":"s","source_snapshot_sha256":"snap",
             "receipt_id":"r","checkpoint_sha256":"c","as_of":cutoff,"available_at":"2022-12-28T00:00:00Z","horizon":1,
             "availability_proxy_days":14,"model_probabilities":models,"selected_model_id":"empirical","selected_p":.4,
             "reason":"DEV_BASELINE_RETAINED","selection_n":24,"selection_brier":dev,"minimum_development_gain":.01,
             "query_season_n":12,"query_season_fallback":False,
             "validation":{"n":12,"positive":5,"per_model":held,"is_held_not_selection":True}},"selection_sha256")
        route=seal({"schema":"APE.PairedMemory.v1","event_id":eid,"family":family,"source_sha256":"s","snapshot_sha256":"snap",
                    "as_of":"2023-01-01","frequency":"SAMPLED_DAILY_EVENT","mode":"SELECTIVE","fixed_at":None,
                    "query_label_used":False,"automatic_dispatch":False,"evidence_scope":"retrospective_reconstructed_OOS_not_native_issued_receipt",
                    "called":True,"router_model":"empirical","used_model":"empirical","history_sha256":"hist",
                    "p_before":.4,"p_after":.4,"p_changed":False,"decision_changed":False,"reason":"ADVISORY_NO_MEMORY_RANK_UNCHANGED"},"route_sha256")
        off=seal(dict(route,called=False,mode="NONE",reason="MODE_DISABLED"),"route_sha256")
        mem={"status":"CALLED","reason":route["reason"],"decision_changed":False,"p_before":.4,"p_after":.4,
             "off_route":off,"on_route":route}
        pair=seal({"status":"PAIRED","p_baseline":.4,"p_candidate":.6,"candidate_raw_p":.7,"reason":None,
                   "event_sha256":eid,"receipt_id":"r","checkpoint_sha256":"c","source_sha256":"s",
                   "source_snapshot_sha256":"snap","cutoff":cutoff,"data_availability_proxy_days":14,"query_label_used":False,"research_selection":selection,
                   "memory":mem,"calibration":{"n":24},
                   "validation":{"n":12,"positive_count":5,"baseline_brier":.2,"candidate_raw_brier":.25,"candidate_brier":.3}},"pair_sha256")
        output={"status":"PAIRED","probability":.4,"event":event,"as_of":cutoff,"source":{"normalized":{"sha256":"s"}},
                "job":{"receipt_id":"r","checkpoint":{"checkpoint_sha256":"c","status":"COMPLETE","receipts":{"j":"r"}}},"paired_probability":pair}
        self.assertEqual(validate_paired_display(output),pair)
        text=answer_text(output)
        for label in ("40.0000%","60.0000%","70.0000%","CANDIDATE WORSE","Memory called, unchanged","DEV_BASELINE_RETAINED"):self.assertIn(label,text)
        for bad in [dict(selection,available_at="2023-01-02T00:00:00Z"),dict(selection,selected_p=.9),dict(selection,event_id="wrong"),
                    dict(selection,model_probabilities={"arbitrary_model":.99},selected_model_id="arbitrary_model",selected_p=.99),
                    dict(selection,model_probabilities={k:v for k,v in models.items() if k!="empirical"}),
                    dict(selection,model_probabilities=dict(models,shrink_recent8=.99)),
                    dict(selection,selection_brier={"arbitrary_model":0}),
                    dict(selection,selected_model_id="seasonal_doy_45",selected_p=.3,reason="DEV_MDE_MET"),
                    dict(selection,minimum_development_gain=.001),dict(selection,reason="UNBOUND"),
                    dict(selection,query_season_n=0,query_season_fallback=True)]:
            forged=seal(dict(pair,research_selection=seal(bad,"selection_sha256")),"pair_sha256")
            with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=forged))
        for bad in [dict(route,snapshot_sha256="wrong"),dict(route,p_after=.8),dict(route,called=False),
                    dict(route,mode="FIXED"),dict(route,family="other"),dict(route,frequency="MONTHLY"),
                    dict(route,query_label_used=True),dict(route,automatic_dispatch=True),dict(route,fixed_at="2022-01-01"),
                    dict(route,evidence_scope="NATIVE"),dict(route,reason="MEMORY_CHANGED_ROUTING"),dict(route,router_model="recent8_raw",p_before=.7,decision_changed=True)]:
            forged=seal(dict(pair,memory=dict(mem,on_route=seal(bad,"route_sha256"))),"pair_sha256")
            with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=forged))
        for bad in [dict(off,mode="SHUFFLED"),dict(off,family="other"),dict(off,query_label_used=True),dict(off,automatic_dispatch=True),
                    dict(off,used_model="recent8_raw",p_after=.7,p_changed=True,decision_changed=True)]:
            forged=seal(dict(pair,memory=dict(mem,off_route=seal(bad,"route_sha256"))),"pair_sha256")
            with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=forged))
        with self.assertRaises(ValueError):validate_paired_display(dict(output,paired_probability=seal(dict(pair,query_label_used=True),"pair_sha256")))
        # If development scores justify a different selected model, exact rule allows it.
        select2=seal(dict(selection,selection_brier=dict(dev,seasonal_doy_45=.18),
                          selected_model_id="seasonal_doy_45",selected_p=.3,reason="DEV_MDE_MET"),"selection_sha256")
        self.assertEqual(validate_paired_display(dict(output,paired_probability=seal(dict(pair,research_selection=select2),"pair_sha256")))["research_selection"]["selected_p"],.3)
        # Truthful unavailable Memory paths remain accepted.
        null=seal(dict(route,called=False,reason="INSUFFICIENT_HISTORY",router_model=None,used_model=None,p_before=None,p_after=None),"route_sha256")
        null_off=seal(dict(null,mode="NONE"),"route_sha256")
        null_mem=dict(mem,status="NOT_CALLED",reason="INSUFFICIENT_HISTORY",p_before=None,p_after=None,off_route=null_off,on_route=null)
        validate_paired_display(dict(output,paired_probability=seal(dict(pair,memory=null_mem),"pair_sha256")))
        absent=seal(dict(pair,memory={"status":"NOT_CALLED","reason":"MEMORY_ROUTE_UNAVAILABLE:ValueError","decision_changed":None,
                                     "p_before":None,"p_after":None,"off_route":None,"on_route":None}),"pair_sha256")
        validate_paired_display(dict(output,paired_probability=absent))
        # Reseal pair to match a different aggregation/time basis: no sampled-daily model may display.
        for wrong in (dict(event,aggregation="count",horizon=7),dict(event,place="HCMC_ERA5_GRID",timezone="ICT",horizon=7)):
            with self.assertRaises(ValueError):
                from ape.research_console_v2 import _validate_research_display
                _validate_research_display(pair,dict(output,event=wrong))

    def test_grid_cutoff_is_actual_ict_origin_not_utc_midnight(self):
        from ape.research_console_v2 import validate_paired_display
        from ape.core import fingerprint
        event={"place":"HCMC_ERA5_GRID","origin":"2019-05-19","timezone":"ICT","horizon":7}
        pair={"status":"CANDIDATE_ABSTAIN","p_baseline":.6,"p_candidate":None,"reason":"DAILY_CANDIDATE_UNSUPPORTED",
              "event_sha256":fingerprint(event),"receipt_id":"r","checkpoint_sha256":"c","source_sha256":"s","cutoff":"2019-05-18T17:00:00Z"}
        seal=lambda x:{**{k:v for k,v in x.items() if k!="pair_sha256"},"pair_sha256":fingerprint({k:v for k,v in x.items() if k!="pair_sha256"})}
        out={"status":"BASELINE","probability":.6,"event":event,"as_of":"2019-05-19T00:00:00+07:00",
             "source":{"normalized":{"sha256":"s"}},"job":{"receipt_id":"r","checkpoint":{"checkpoint_sha256":"c","status":"COMPLETE","receipts":{"j":"r"}}},"paired_probability":seal(pair)}
        validate_paired_display(out)
        with self.assertRaises(ValueError):validate_paired_display(dict(out,paired_probability=seal(dict(pair,cutoff="2019-05-19T00:00:00Z"))))
    def test_mode_rejects_transfer_binding_in_paired(self):
        from ape.research_console_v2 import ask_shared
        with self.assertRaises(ValueError):ask_shared("q","a","b",mode="paired",freeze_ref={"url":"bad"})
    def test_receipt_json_rejects_nan(self):
        with self.assertRaises(ValueError):result_text({"probability":float("nan")})
    def test_empty_question(self):
        c=ConsoleController("a","b")
        with self.assertRaises(ValueError):c.submit(" ")

if __name__=="__main__":unittest.main()
