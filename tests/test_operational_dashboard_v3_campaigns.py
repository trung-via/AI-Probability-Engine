import tempfile,unittest
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
from ape import research_supervisor_v2 as v
from ape import operational_dashboard_v3 as dashboard
from ape.core import code_fingerprint,canonical_json
from test_research_supervisor_v2 import fixture

NOW="2026-12-27T12:00:10Z"
READ="2026-12-27T12:00:09Z"

class TestCampaignReadback(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def item(self,name,candidates,parents=None):
        payload,source,raw=fixture(self.root,name,candidates)
        return {"name":name,"payload":payload,"source":source,"seconds":10,"dependencies":parents or [],"scope":"SYNTHETIC_FIXTURE"},raw
    def campaign(self,name,items,raw,*,jobs=None):
        path=self.root/(name+".sqlite")
        cp=v.initialize_technical(path,items,{"jobs":jobs or len(items),"fits":20000,"seconds":100},raw_paths=raw)
        return path,cp
    def complete(self,name):
        item,raw=self.item(name,["recent"])
        path,cp=self.campaign(name,[item],{name:raw})
        end=v.run_next(path,expected_checkpoint_sha256=cp["checkpoint_sha256"])
        self.assertEqual(end["status"],"COMPLETE")
        return path,end
    def entry(self,path,cp):
        return {"path":str(path),"sha256":sha256(path.read_bytes()).hexdigest(),
                "code_sha256":code_fingerprint(),"checkpoint_sha256":cp["checkpoint_sha256"],"observed_at":READ}
    def process(self,e,cp,pid,start,end,filename):
        p=self.root/filename
        raw={"schema":dashboard.PROCESS_SCHEMA,"batch_sha256":cp["batch_sha256"],"checkpoint_sha256":cp["checkpoint_sha256"],
            "pid":pid,"started_at":start,"ended_at":end,"elapsed_ms":4000,"cpu_ms":None,
            "peak_rss_bytes":None,"queue_wait_ms":None,"exit_code":0}
        p.write_text(canonical_json(raw),encoding="utf-8")
        e["process"]={"path":str(p),"sha256":sha256(p.read_bytes()).hexdigest()}
        return raw,p
    def test_two_exact_ledgers_and_observed_overlap_fixture_only(self):
        pa,ca=self.complete("A");pb,cb=self.complete("B")
        a,b=self.entry(pa,ca),self.entry(pb,cb)
        self.process(a,ca,11,"2026-12-27T12:00:00Z","2026-12-27T12:00:04Z","p1.json")
        self.process(b,cb,12,"2026-12-27T12:00:02Z","2026-12-27T12:00:06Z","p2.json")
        before=[pa.read_bytes(),pb.read_bytes()]
        with patch.object(v,"run_v3",side_effect=AssertionError("no fit")):
            report=dashboard.read_technical_campaign_projection([a,b],as_of=NOW)
            html=dashboard.render_technical_campaign_dashboard([a,b],as_of=NOW,expected_sha256=report["dashboard_sha256"])
        self.assertEqual([pa.read_bytes(),pb.read_bytes()],before)
        self.assertEqual(report["process_coverage"],{"observed":2,"total":2})
        self.assertEqual(report["observed_process_overlap"][0]["overlap_ms"],2000)
        self.assertEqual(report["observed_process_overlap"][0]["job_scopes"],["SYNTHETIC_FIXTURE"])
        self.assertEqual(report["scientific_independence"],"NOT_ESTABLISHED")
        self.assertFalse(report["formal_gate_advanced"]);self.assertIn("SYNTHETIC_FIXTURE",html)
        for c,cp in zip(report["campaigns"],(ca,cb)):
            self.assertEqual(c["actual_completed_fits"],cp["actual_fits_completed"])
            self.assertEqual(c["jobs"][0]["scope"],"SYNTHETIC_FIXTURE")
            group=c["jobs"][0]["run"]["common_cohort_rank"][0]
            self.assertEqual(group["rows"][0]["common_count"],group["common_count"])
            self.assertIn("Descriptive same-cohort ranking",html)
            self.assertIn("Exact job, parent, receipt and source pins",html)
            self.assertIsNone(c["process"]["cpu_ms"])
            self.assertEqual(c["jobs"][0]["receipt_id"],next(iter(cp["receipts"].values())))
    def test_unknown_process_and_bad_pins_duplicate_rejected(self):
        pa,ca=self.complete("A");a=self.entry(pa,ca)
        report=dashboard.read_technical_campaign_projection([a],as_of=NOW)
        self.assertIsNone(report["campaigns"][0]["process"])
        self.assertEqual(report["observed_process_overlap"],[])
        for k in ("sha256","code_sha256","checkpoint_sha256"):
            forged={**a,k:"0"*64}
            with self.assertRaises(ValueError):dashboard.read_technical_campaign_projection([forged],as_of=NOW)
        with self.assertRaises(ValueError):dashboard.read_technical_campaign_projection([a,a],as_of=NOW)
        with self.assertRaises(ValueError):dashboard.render_technical_campaign_dashboard([a],as_of=NOW,expected_sha256="0"*64)
    def test_process_counters_are_not_ledger_authority(self):
        pa,ca=self.complete("A");a=self.entry(pa,ca)
        raw,p=self.process(a,ca,11,"2026-12-27T12:00:00Z","2026-12-27T12:00:04Z","proc.json")
        for change in ({"checkpoint_sha256":"0"*64},{"elapsed_ms":9000},{"actual_completed_fits":999},{"ended_at":"2026-12-27T12:01:00Z"}):
            p.write_text(canonical_json({**raw,**change}),encoding="utf-8");a["process"]["sha256"]=sha256(p.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):dashboard.read_technical_campaign_projection([a],as_of=NOW)
    def test_injected_interrupt_expiry_independent_child_and_budget(self):
        a,ra=self.item("A",["recent"]);child,rc=self.item("C",["recent","seasonal_empirical"],["A"]);b,rb=self.item("B",["recent"])
        path,cp=self.campaign("fault",[a,child,b],{"A":ra,"C":rc,"B":rb},jobs=2)
        with patch.object(v,"run_v3",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):v.run_next(path,expected_checkpoint_sha256=cp["checkpoint_sha256"])
        active=v.read_checkpoint(path)
        self.assertEqual(active["status"],"RUNNING")
        with patch.object(v.time,"time_ns",return_value=active["active_job"]["expiry_ns"]+1):
            unknown=v.resume(path,expected_checkpoint_sha256=active["checkpoint_sha256"])
        end=v.run_next(path,expected_checkpoint_sha256=unknown["checkpoint_sha256"])
        self.assertEqual(end["status"],"PARTIAL")
        before=path.read_bytes()
        self.assertEqual(v.run_next(path,expected_checkpoint_sha256=end["checkpoint_sha256"]),end)
        self.assertEqual(path.read_bytes(),before)
        report=dashboard.read_technical_campaign_projection([self.entry(path,end)],as_of=NOW)
        c=report["campaigns"][0];self.assertEqual([j["state"] for j in c["jobs"]],["UNKNOWN_EFFECT","BLOCKED_PARENT","COMPLETE"])
        self.assertEqual(c["reserved"]["jobs"],2);self.assertEqual(c["unresolved_usage"],"UNKNOWN")
        self.assertEqual(c["control_counts"]["START"],2)
        self.assertEqual(c["actual_completed_fits"],end["actual_fits_completed"])
