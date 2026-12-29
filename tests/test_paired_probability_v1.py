import unittest,copy,tempfile,sqlite3
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
from ape import paired_probability_v1 as p
from ape import probability_question_research as r
from ape.core import fingerprint
from ape import probability_question_v2 as q
CODE="a"*64
def data():
    event={"place":"DE_BILT","variable":"temperature_min","origin":"2023-10-05","horizon":1,
           "aggregation":"daily","timezone":"UTC","comparison":"<","threshold":6.4}
    origin=date.fromisoformat(event["origin"])
    def target(d,i):
        return {"target_id":f"q{i}","series_id":event["place"],"spec":{"kind":"binary"},
                "target_definition":"Q2:"+fingerprint({k:v for k,v in event.items() if k!="origin"}),
                "origin":q.iso(d),"target_start":q.iso(d+timedelta(days=1)),
                "target_end":q.iso(d+timedelta(days=2)),"horizon_seconds":172800}
    report={"reconciled_at":q.iso(origin),"issuances":[],"paired_rows":[],
            "snapshot_sha256":"b"*64,"run_sha256":"c"*64}
    for i in range(81):
        d=origin-timedelta(days=(80-i)*14)
        t=target(d,i);y=i%2
        old=target(d-timedelta(days=30),-i-100)
        source={"target":t,"train":[{"target":old,"available_at":q.iso(d-timedelta(days=14)),"label":1},
                                       {"target":old,"available_at":q.iso(d-timedelta(days=14)),"label":0}],
                "development":[]}
        sh=fingerprint(source)
        forecasts=[{"prediction":{"candidate_id":m,"state":"PREDICT","distribution":{"kind":"binary","p":prob},
                    "target":t,"source_sha256":sh,"code_sha256":CODE,"available_at":q.iso(d-timedelta(days=14)),
                    "prediction_sha256":"d"*64,"model_sha256":"e"*64}} for m,prob in (("empirical",.5),("recent",.4))]
        report["issuances"].append({"source":source,"source_sha256":sh,"forecasts":forecasts})
        row={k:t[k] for k in ("target_id","series_id","target_definition","origin","target_end","horizon_seconds")}
        row.update(representation="binary",candidate_id="recent",baseline_id="empirical",metric="binary_brier",
                   paired=i<80,outcome=y if i<80 else None,outcome_status="RESOLVED" if i<80 else "UNKNOWN",
                   label_available_at=q.iso(d+timedelta(days=16)) if i<80 else None,
                   candidate_state="PREDICT",baseline_state="PREDICT",baseline_loss=(.5-y)**2,
                   candidate_loss=(.4-y)**2)
        # Last historical row is not yet mature at query, so omit its label.
        if i==79:row.update(paired=False,outcome=None,outcome_status="UNKNOWN",label_available_at=None)
        report["paired_rows"].append(row)
    baseline={"as_of":q.iso(origin),"probability":.5,"source":{"normalized":{"sha256":"1"*64},"availability_proxy_days":14},
              "job":{"checkpoint":{"checkpoint_sha256":"2"*64}}}
    return event,baseline,report

class PairTests(unittest.TestCase):
    def derive(self,x):
        with patch("ape.paired_probability_v1.code_fingerprint",return_value=CODE):
            return p.derive(*x,"3"*64)
    def test_pair_binding_and_calibration(self):
        x=data();out=self.derive(x)
        self.assertEqual(out["p_baseline"],.5)
        self.assertTrue(0<=out["p_candidate"]<=1)
        self.assertEqual(out["pair_sha256"],fingerprint({k:v for k,v in out.items() if k!="pair_sha256"}))
        self.assertFalse(out["query_label_used"])
        self.assertGreater(out["calibration"]["purged"],0)
        self.assertEqual(out["model"],"recent8_intercept_calibrated")
    def test_event_site_horizon_and_label_leak(self):
        for kind in ("site","horizon","query","future_train","nonfinite","out_of_range"):
            x=data();report=x[2];latest=report["issuances"][-1]
            if kind=="site":latest["source"]["target"]["series_id"]="BER"
            if kind=="horizon":latest["source"]["target"]["horizon_seconds"]=86400
            if kind=="query":report["paired_rows"][-1]["outcome"]=1
            if kind=="future_train":latest["source"]["train"][0]["available_at"]="2025-01-01T00:00:00Z"
            if kind=="nonfinite":latest["forecasts"][1]["prediction"]["distribution"]["p"]=float("nan")
            if kind=="out_of_range":latest["forecasts"][1]["prediction"]["distribution"]["p"]=1.1
            with self.subTest(kind=kind),self.assertRaises(p.PairUnavailable):
                self.derive(x)
    def test_payload_never_uses_query_value(self):
        event=q.parse_question("Xac suat nhiet do toi thieu De Bilt UTC ngay mai duoi 6.4 C, tai 2023-10-05?")["event"]
        origin=date.fromisoformat(event["origin"])
        values={q.FIRST+timedelta(days=i):float(i%11) for i in range((origin-q.FIRST).days+3)}
        source={"availability_proxy_days":14,"source_url":"https://example.invalid/fixture","license":"fixture"}
        a=q.payload(event,values,source)
        values[origin+timedelta(days=1)]=object()
        b=q.payload(event,values,source)
        self.assertEqual(a,b)
        self.assertIsNone(b["observations"][-1]["label"])
        self.assertIsNone(b["observations"][-1]["available_at"])

    def test_missing_source_no_new_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);jobs=root/"jobs"
            out=r.ask_paired("Xac suat nhiet do toi thieu De Bilt UTC ngay mai duoi 6.4 C, tai 2023-10-05?",root,jobs)
            self.assertIsNone(out["paired_probability"]["p_candidate"])
            self.assertIsNone(out["paired_probability"]["p_baseline"])
            self.assertFalse(jobs.exists())
    def test_uncertain_baseline_call_never_claims_clean_abstention(self):
        question="Xac suat nhiet do toi thieu De Bilt UTC ngay mai duoi 6.4 C, tai 2023-10-05?"
        with patch.object(q,"ask",side_effect=OSError("interrupted after possible start")) as ask:
            out=r.ask_paired(question,"data","jobs",run=True)
            self.assertEqual(ask.call_count,1)
            self.assertEqual(out["status"],"UNKNOWN_NO_REPLAY")
            self.assertEqual(out["reason"],"PAIR_BASELINE_EFFECT_UNKNOWN_NO_REPLAY")
            self.assertIsNone(out["paired_probability"]["p_baseline"])
            self.assertIsNone(out["paired_probability"]["p_candidate"])
        with patch.object(q,"ask",side_effect=OSError("read failed")) as ask:
            out=r.ask_paired(question,"data","jobs",run=False)
            self.assertEqual(ask.call_count,1)
            self.assertEqual(out["status"],"ABSTAIN")
            self.assertEqual(out["reason"],"PAIR_BASELINE_RECEIPT_INVALID")
    def test_candidate_abstain_keeps_native_baseline_cutoff(self):
        e,baseline,_=data()
        baseline.update(status="BASELINE",event=e,answer_vi="historical",source={"normalized":{"sha256":"1"*64}},
                        job={"ledger_path":"never-read","receipt_id":"3"*64,
                             "checkpoint":{"checkpoint_sha256":"2"*64}})
        with patch.object(q,"ask",return_value=baseline), patch.object(r.supervisor,"read_receipts",side_effect=OSError("read blocked")):
            out=r.ask_paired("historical",None,None)
        self.assertEqual(out["paired_probability"]["status"],"CANDIDATE_ABSTAIN")
        self.assertEqual(out["paired_probability"]["cutoff"],baseline["as_of"])
        self.assertEqual(out["paired_probability"]["p_baseline"],.5)
        self.assertIsNone(out["paired_probability"]["p_candidate"])
    def test_sqlite_effect_exception_and_receipt_failure(self):
        for error in (sqlite3.OperationalError("locked after possible START"),RuntimeError("worker failed")):
            for run,expect in ((True,"UNKNOWN_NO_REPLAY"),(False,"ABSTAIN")):
                with patch.object(q,"ask",side_effect=error) as ask:
                    out=r.ask_paired("historical",None,None,run=run)
                    self.assertEqual(ask.call_count,1)
                    self.assertEqual(out["status"],expect)
                    self.assertIsNone(out["paired_probability"]["p_baseline"])
                    self.assertIsNone(out["paired_probability"]["p_candidate"])
        e,baseline,_=data()
        baseline.update(status="BASELINE",event=e,answer_vi="historical",
                        job={"ledger_path":"never-read","receipt_id":"3"*64,
                             "checkpoint":{"checkpoint_sha256":"2"*64}})
        with patch.object(q,"ask",return_value=baseline), patch.object(r.supervisor,"read_receipts",side_effect=sqlite3.OperationalError("locked read")):
            out=r.ask_paired("historical",None,None)
        self.assertEqual(out["paired_probability"]["cutoff"],baseline["as_of"])
        self.assertEqual(out["paired_probability"]["p_baseline"],.5)
        self.assertIsNone(out["paired_probability"]["p_candidate"])


class ResearchSelectionTests(unittest.TestCase):
    def fixture(self):
        event,baseline,report=data()
        # Native two-point training with distinct chronological origins and matching recent p.
        for issue,row in zip(report["issuances"],report["paired_rows"]):
            tr=issue["source"]["train"]
            tr[1]["target"]=copy.deepcopy(tr[1]["target"])
            tr[1]["target"]["target_id"]+="b"
            old=date.fromisoformat(tr[1]["target"]["origin"][:10])+timedelta(days=1)
            tr[1]["target"]["origin"]=q.iso(old)
            tr[1]["target"]["target_start"]=q.iso(old+timedelta(days=1))
            tr[1]["target"]["target_end"]=q.iso(old+timedelta(days=2))
            issue["forecasts"][1]["prediction"]["distribution"]["p"]=.5
            if row["paired"]:row["candidate_loss"]=(.5-row["outcome"])**2
        return event,baseline,report
    def derive(self,x,enabled):
        with patch("ape.paired_probability_v1.code_fingerprint",return_value=CODE):
            return p.derive(*x,"3"*64,research_selection=enabled)
    def test_additive_and_baseline_fallback(self):
        x=self.fixture()
        prior=self.derive(x,False);new=self.derive(x,True)
        # Only the opt-in selection and its verified native TRAIN history anchor are added.
        self.assertNotIn("query_history_sha256",prior)
        self.assertEqual({k:v for k,v in prior.items() if k!="pair_sha256"},{k:v for k,v in new.items() if k not in ("pair_sha256","research_selection","query_history_sha256")})
        z=new["research_selection"]
        train=x[2]["issuances"][-1]["source"]["train"]
        history=[{"origin":r["target"]["origin"][:10],"available_at":r["available_at"][:10],"label":r["label"]} for r in train]
        self.assertEqual(new["query_history_sha256"],fingerprint(history))
        self.assertEqual(z["model_catalog"]["history_sha256"],new["query_history_sha256"])
        self.assertEqual(z["selected_model_id"],"empirical");self.assertEqual(z["selected_p"],.5)
        self.assertEqual(z["reason"],"DEV_BASELINE_RETAINED")
        self.assertEqual(z["selection_sha256"],fingerprint({k:v for k,v in z.items() if k!="selection_sha256"}))
        self.assertTrue(z["query_season_fallback"])
    def test_held_labels_cannot_change_selection(self):
        x=self.fixture();first=self.derive(x,True)["research_selection"]
        rep=x[2]
        # Change only last historical mature held outcome; frozen dev/cal unchanged.
        row=next(r for r in reversed(rep["paired_rows"]) if r["paired"])
        row["outcome"]=1-row["outcome"]
        row["candidate_loss"]=row["baseline_loss"]=(.5-row["outcome"])**2
        second=self.derive(x,True)["research_selection"]
        for k in ("selected_model_id","selected_p","selection_slice_sha256","selection_brier"):
            self.assertEqual(first[k],second[k])
        self.assertNotEqual(first["validation"]["evaluation_sha256"],second["validation"]["evaluation_sha256"])
    def test_research_selection_scope_rejects_non_daily(self):
        for delta in ({"horizon":7},{"aggregation":"count"},{"timezone":"ICT"}):
            event,baseline,report=self.fixture()
            with self.assertRaisesRegex(p.PairUnavailable,"PAIR_RESEARCH_SAMPLED_DAILY_ONLY"):
                p.derive({**event,**delta},baseline,report,"3"*64,research_selection=True)

    def test_native_mismatch_refuses_research_only(self):
        x=self.fixture()
        last=x[2]["issuances"][-1]
        last["forecasts"][1]["prediction"]["distribution"]["p"]=.49
        with self.assertRaises(p.PairUnavailable):self.derive(x,True)


if __name__=="__main__":unittest.main()
