import copy,hashlib,json,pathlib,tempfile,unittest
from ape.core import fingerprint, canonical_json
from ape.operational_dashboard_v3 import read_dashboard,render_html,summarize_benchmark,summarize_queue
from tests.test_shadow_walk_v3 import actual_fixture
from ape.shadow_walk_v3 import freeze_pair,assess_pair
from ape.algorithm_walk_v3 import demo_fixture,run
from ape.source_registry_v1 import seal_source

def sealed(v,k):return {**v,k:fingerprint(v)}
class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a,b,args=actual_fixture()
        payload=demo_fixture();payload["targets"]=[t for t in payload["targets"] if t["series_id"]=="binary" and t["horizon_seconds"]==86400]
        ids={t["target_id"] for t in payload["targets"]};payload["observations"]=[r for r in payload["observations"] if r["target_id"] in ids]
        payload["config"]["candidates"]=["seasonal_empirical","beta_binomial"]
        payload["provenance"]["source_url"]="https://example.invalid/original-synthetic-fixture"
        cls.payload=payload;cls.benchmark=run(payload)
        raw=canonical_json(payload).encode();prov=payload["provenance"]
        cls.record=seal_source({"semantics":{"source_family":"synthetic fixture","dataset_id":"fixture","cohort_id":"test","target_definition":"binary","units":"binary","timezone":prov["timezone"],"revision_policy":"fixture","availability_basis":prov["availability_basis"],"frequency":"daily","transformation_id":"fixture"},
            "source_url":prov["source_url"],"license":prov["license"],"snapshot_sha256":hashlib.sha256(raw).hexdigest(),"snapshot_bytes":len(raw),"format":"json","adapter":"fixture","published_at":None,"availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":None,"retention":"ALLOWED"})
        x=freeze_pair(a,b,**args)
        cls.shadow=assess_pair(x,expected_sha256=x["bridge_sha256"],as_of="2024-01-11T00:00:00Z",observations=[])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def save(self,name,v,when="2026-12-27T10:00:00Z"):
        p=self.root/(name+".json");p.write_text(json.dumps(v),encoding="utf-8")
        return {"path":str(p),"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"observed_at":when}
    def bench_entry(self,when="2026-12-27T10:00:00Z"):
        e=self.save("benchmark",self.benchmark,when)
        for k,v in (("catalog",self.payload),("source_record",self.record)):
            d=self.save(k,v);d.pop("observed_at");e[k]=d
        return e
    def summarize(self,v):
        vals=[canonical_json(x).encode() for x in (v,self.payload,self.record)]
        pins=[hashlib.sha256(x).hexdigest() for x in vals]
        return summarize_benchmark(vals[0],expected_report_sha256=pins[0],payload_raw=vals[1],expected_payload_sha256=pins[1],source_raw=vals[2],expected_source_sha256=pins[2])
    def test_missing_stale_unknown_and_privacy(self):
        row=self.bench_entry("2026-12-25T10:00:00Z")
        report=read_dashboard({"benchmark":row,"shadow":self.save("shadow",self.shadow)},as_of="2026-12-27T11:00:00Z")
        self.assertEqual(report["sections"]["benchmark"]["state"],"STALE_READBACK")
        self.assertEqual(report["sections"]["queue"]["state"],"UNKNOWN")
        self.assertEqual(report["sections"]["shadow"]["summary"]["arms"][1]["unknown"],1)
        s=report["sections"]["benchmark"]["summary"]
        self.assertEqual(s["candidate_rows"],s["issued_targets"]*len(s["models"]))
        text=render_html(report,expected_sha256=report["dashboard_sha256"])
        for token in ("target_definition","source_url","binary-1-08","synthetic:ape-v2-fixture",str(self.root)):
            self.assertNotIn(token,text)
        self.assertIn("UNKNOWN",text)
    def test_wrong_byte_pin_future(self):
        e=self.save("benchmark",self.benchmark)
        with self.assertRaises(ValueError):read_dashboard({"benchmark":dict(e,sha256="0"*64)},as_of="2026-12-27T11:00:00Z")
        with self.assertRaises(ValueError):read_dashboard({"benchmark":e},as_of="2026-12-27T09:00:00Z")
    def test_nested_model_and_pair_integrity(self):
        v=copy.deepcopy(self.benchmark);v["paired_rows"].append(v["paired_rows"][0]);v.pop("run_sha256")
        with self.assertRaises(ValueError):self.summarize(sealed(v,"run_sha256"))
        v=copy.deepcopy(self.benchmark);i=v["issuances"][0];i["forecasts"][0]["actual_model"]["parameters"]["tamper"]=0
        i.pop("issuance_sha256");v["issuances"][0]=sealed(i,"issuance_sha256");v.pop("run_sha256")
        with self.assertRaises(ValueError):self.summarize(sealed(v,"run_sha256"))
    def test_queue_unknown_not_zero(self):
        q=sealed({"version":"APE.ResearchLoop.v3","formal_gates_advanced":False,"external_effects_authorized":False,
            "items":[{"hypothesis_id":"a"*64,"status":"UNKNOWN_EFFECT","spent_units":1}],
            "spent_units":1,"remaining_units":2,"event_count":2},"checkpoint_sha256")
        self.assertEqual(summarize_queue(q)["states"]["UNKNOWN_EFFECT"],1)
        q.pop("checkpoint_sha256");q["spent_units"]=0
        with self.assertRaises(ValueError):summarize_queue(sealed(q,"checkpoint_sha256"))
    def test_supervisor_reservation_and_scope(self):
        j={"handler":"BENCHMARK_V3","parent_receipt_ids":[],"mode":"offline",
           "dataset_sha256":"a"*64,"protocol_sha256":"b"*64,"seconds":10,"fit_units":2}
        job=sealed(j,"job_id")
        q=sealed({"version":"APE.ResearchSupervisor.v1","formal_gate_advanced":False,
            "external_effects_authorized":False,"items":[{**job,"status":"UNKNOWN_EFFECT","receipt_id":None,"attempted_fits":None}],
            "budget":{"jobs":2,"fits":4,"seconds":20},"spent":{"jobs":1,"fits":2,"seconds":10},
            "remaining":{"jobs":1,"fits":2,"seconds":10},"event_count":2},"checkpoint_sha256")
        r=summarize_queue(q)
        self.assertEqual(r["states"]["UNKNOWN_EFFECT"],1)
        self.assertEqual(r["units"]["fits"],{"reserved":2,"remaining":2})
        self.assertEqual(r["actual_completed_fits"],0)
        self.assertEqual(r["actual_fits_status"],"PARTIAL_UNKNOWN_EFFECT_OR_ACTIVE")
        self.assertEqual(r["elapsed_handler_time"],"UNKNOWN_NOT_IN_CHECKPOINT")
        q.pop("checkpoint_sha256");q["remaining"]["fits"]=4
        with self.assertRaises(ValueError):summarize_queue(sealed(q,"checkpoint_sha256"))
    def test_resealed_projection_cannot_display_raw(self):
        report=read_dashboard({"benchmark":self.bench_entry()},as_of="2026-12-27T11:00:00Z")
        pin=report.pop("dashboard_sha256");report["sections"]["benchmark"]["summary"]["raw_private"]="SECRET"
        with self.assertRaises(ValueError):render_html(sealed(report,"dashboard_sha256"),expected_sha256=pin)
        forged=sealed(report,"dashboard_sha256")
        with self.assertRaises(ValueError):render_html(forged,expected_sha256=forged["dashboard_sha256"])
    def test_numeric_forgery_and_metadata_only(self):
        v=copy.deepcopy(self.benchmark);p=next(x for x in v["paired_rows"] if x["paired"]);p["candidate_loss"]=-100;v.pop("run_sha256")
        with self.assertRaises(ValueError):self.summarize(sealed(v,"run_sha256"))
        r=read_dashboard({"benchmark":self.save("bench",self.benchmark)},as_of="2026-12-27T11:00:00Z")
        self.assertEqual(r["sections"]["benchmark"]["state"],"METADATA_ONLY")
        self.assertNotIn("models",r["sections"]["benchmark"]["summary"])
    def test_forged_freshness_and_counts(self):
        r=read_dashboard({"benchmark":self.bench_entry("2026-12-25T00:00:00Z")},as_of="2026-12-27T11:00:00Z")
        r.pop("dashboard_sha256");r["sections"]["benchmark"]["state"]="VERIFIED_READBACK"
        fake=sealed(r,"dashboard_sha256")
        with self.assertRaises(ValueError):render_html(fake,expected_sha256=fake["dashboard_sha256"])
        r["sections"]["benchmark"]["state"]="STALE_READBACK";r["sections"]["benchmark"]["summary"]["models"][0]["adverse"]=999999
        fake=sealed(r,"dashboard_sha256")
        with self.assertRaises(ValueError):render_html(fake,expected_sha256=fake["dashboard_sha256"])
if __name__=="__main__":unittest.main()
