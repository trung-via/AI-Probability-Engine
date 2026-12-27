"""Synthetic operational fixture; no actual public provider calls, no live forecasts."""
import hashlib, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from ape import research_supervisor_v2 as v
from ape.core import code_fingerprint, fingerprint
from ape.operational_dashboard_v3 import (read_supervisor_v2_projection,read_dashboard_v2,render_dashboard_v2)
import test_research_supervisor_v2 as fixtures
from test_research_loop_v3 import memory_fixture
from tests.test_shadow_walk_v3 import actual_fixture
from ape.shadow_walk_v3 import freeze_pair,assess_pair

class SupervisorDashboardV2Tests(unittest.TestCase):
    def setUp(self):
        # Reuse supervisor owner's exact synthetic source and transfer protocol;
        # do not duplicate schema or generate a second source fixture.
        self.fixture=fixtures.TestV2(methodName="test_pause_pin_terminal_and_no_replay")
        self.fixture.setUp();self.root=self.fixture.root;self.p=self.fixture.q
        self.a,self.s,self.raw=self.fixture.a,self.fixture.s,self.fixture.raw
        self.transfer=self.fixture.transfer
        self.budget={"jobs":4,"fits":20000,"seconds":100};self.seconds={k:20 for k in v.JOBS}
    def tearDown(self):self.fixture.tearDown()
    def init(self):
        return v.initialize(self.p,self.a,self.s,memory_fixture(),transfer=self.transfer,budget=self.budget,job_seconds=self.seconds,raw_path=self.raw)
    def entry(self,c,when="2026-12-27T10:00:00Z"):
        return {"path":str(self.p),"sha256":hashlib.sha256(self.p.read_bytes()).hexdigest(),
           "checkpoint_sha256":c["checkpoint_sha256"],"code_sha256":code_fingerprint(),"observed_at":when}
    def view(self,e,now="2026-12-27T11:00:00Z"):
        return read_supervisor_v2_projection(e,as_of=now)
    def run_next(self,c):
        return v.run_next(self.p,expected_checkpoint_sha256=c["checkpoint_sha256"])
    def test_ready_then_paused_completed_actual_usage(self):
        c=self.init();ready=self.view(self.entry(c))["summary"];self.assertEqual(ready["actual_completed_fits"],0)
        self.assertEqual(ready["peak_ram_bytes"],"UNKNOWN_NOT_MEASURED")
        c=self.run_next(c);c=v.pause(self.p,expected_checkpoint_sha256=c["checkpoint_sha256"])
        e=self.entry(c);before=self.p.read_bytes()
        with patch.object(v,"run_v3",side_effect=AssertionError("no refit")),patch.object(v,"_connect_existing",side_effect=AssertionError("no RW path")):
            p=self.view(e)["summary"]
            self.assertEqual(p["actual_completed_fits"],c["actual_fits_completed"]);self.assertEqual(p["elapsed_handler_ms_completed"],c["elapsed_ms_completed"])
            self.assertEqual(p["reserved"]["fits"],c["reserved_fits"]);self.assertGreaterEqual(p["reserved"]["fits"],p["actual_completed_fits"])
            self.assertEqual(p["status"],"PARTIAL");self.assertEqual(p["control_counts"]["PAUSE"],1)
            g1=p["runs"]["G1_BENCHMARK"];self.assertGreater(g1["baseline_issued_counts"]["issued"],0)
            self.assertNotIn("empirical",{r["model"] for r in g1["models"]})
            d=read_dashboard_v2({},e,as_of="2026-12-27T11:00:00Z")
            html=render_dashboard_v2({},e,as_of="2026-12-27T11:00:00Z",expected_sha256=d["dashboard_sha256"])
            self.assertIn("completed handler",html);self.assertIn("UNKNOWN_NOT_MEASURED",html)
            self.assertIn("Job hoàn thành",html);self.assertIn("1/4",html)
            self.assertLess(html.index("supervisor-overview"),html.index("Benchmark |"))
            self.assertIn(f'{p["actual_completed_fits"]}/{p["reserved"]["fits"]}',html)
            self.assertNotIn(str(self.root),html);self.assertNotIn("example.invalid",html)
            with self.assertRaises(ValueError):render_dashboard_v2({},e,as_of="2026-12-27T11:00:00Z",expected_sha256="0"*64)
        self.assertEqual(before,self.p.read_bytes())
        resumed=v.resume(self.p,expected_checkpoint_sha256=c["checkpoint_sha256"]);d=self.run_next(resumed)
        current=self.view(self.entry(d))["summary"];self.assertEqual(current["control_counts"]["RESUME"],1)
        self.assertEqual(current["control_counts"]["FINISH"],len(d["receipts"]))
        self.assertEqual(current["development_rank"]["development_only"],True)
    def test_bad_pins_freshness_and_unquiescent(self):
        c=self.init();e=self.entry(c)
        for key in ("sha256","checkpoint_sha256","code_sha256"):
            with self.assertRaises(ValueError):self.view(dict(e,**{key:"0"*64}))
        with self.assertRaises(ValueError):self.view(e,"2026-12-26T00:00:00Z")
        self.assertEqual(self.view(e,"2026-12-29T00:00:00Z")["state"],"STALE_READBACK")
        wal=Path(str(self.p)+"-wal");wal.write_bytes(b"unquiescent")
        with self.assertRaises(ValueError):self.view(e)
    def test_exhausted_and_unknown_not_replayed(self):
        self.budget["fits"]=1;c=self.init();c=self.run_next(c)
        q=self.view(self.entry(c))["summary"];self.assertEqual(q["status"],"EXHAUSTED")
        self.assertEqual(q["actual_completed_fits"],0);self.assertEqual(q["control_counts"]["EXHAUSTED"],1)
        # A separate synthetic ledger; do not reset existing one.
        self.p=self.root/"unknown.sqlite";self.budget["fits"]=20000;c=self.init()
        with patch.object(v,"run_v3",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):self.run_next(c)
        active=v.read_checkpoint(self.p);s=self.view(self.entry(active))["summary"]
        self.assertEqual(s["status"],"RUNNING");self.assertEqual(s["active_slots"],1);self.assertEqual(s["actual_completed_fits"],0)
        with patch.object(v.time,"time_ns",return_value=active["active_job"]["expiry_ns"]+1):
            end=v.resume(self.p,expected_checkpoint_sha256=active["checkpoint_sha256"])
        before=self.p.read_bytes()
        with patch.object(v,"run_v3",side_effect=AssertionError("no replay")):
            s=self.view(self.entry(end))["summary"]
        self.assertEqual(s["status"],"UNKNOWN");self.assertEqual(s["control_counts"]["UNKNOWN"],1)
        self.assertEqual(s["unresolved_usage"],"UNKNOWN_ACTIVE_OR_INTERRUPTED")
        self.assertEqual(s["actual_completed_fits"],0);self.assertGreater(s["reserved"]["fits"],0);self.assertEqual(before,self.p.read_bytes())
    def test_absent_is_unknown_not_zero(self):
        d=read_dashboard_v2({},None,as_of="2026-12-27T11:00:00Z")
        self.assertEqual(d["supervisor_v2"]["state"],"UNKNOWN")
        self.assertNotIn("summary",d["supervisor_v2"])
        html=render_dashboard_v2({},None,as_of="2026-12-27T11:00:00Z",expected_sha256=d["dashboard_sha256"])
        self.assertIn("No pinned V2 snapshot supplied",html);self.assertIn("các chỉ số chưa biết",html)
    def test_synthetic_shadow_only_pinned_and_idempotent(self):
        a,b,args=actual_fixture();bridge=freeze_pair(a,b,**args);pin=bridge["bridge_sha256"]
        with self.assertRaises(ValueError):assess_pair(bridge,expected_sha256="0"*64,as_of="2024-01-11T00:00:00Z",observations=[])
        r={"target_id":args["target_id"],"label":1,"revision":0,"available_at":"2024-01-10T01:00:00Z","source_sha256":"a"*64}
        def score(rows):return assess_pair(bridge,expected_sha256=pin,as_of="2024-01-11T00:00:00Z",observations=rows)
        self.assertEqual(score([r]),score([r,r]))
        with self.assertRaises(ValueError):score([r,dict(r,label=0)])
        self.assertFalse(bridge["v3"]["external_timestamp_verified"])
        self.assertNotEqual(bridge["v2"]["manifest"]["model_sha256"],bridge["v3"]["manifest"]["model_sha256"])
