import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
from ape import research_supervisor_v2 as v
from ape.algorithm_walk_v3 import demo_fixture
from ape.research_supervisor_v1 import source_binding
from ape.source_registry_v1 import seal_source
from ape.core import fingerprint
from hashlib import sha256
from datetime import datetime,timedelta
from test_research_loop_v3 import memory_fixture

def fixture(root,name,candidates):
    x=demo_fixture()
    x["targets"]=[t for t in x["targets"] if t["series_id"]=="count"]
    ids={t["target_id"] for t in x["targets"]}
    x["observations"]=[r for r in x["observations"] if r["target_id"] in ids]
    x["config"]["candidates"]=candidates
    # Deliberately planted engineering control: stable late regime; not science.
    x["observations"]=[{"target_id":t["target_id"],"revision_id":"r1","available_at":None,"label":None} for t in x["targets"]]
    targets={t["target_id"]:t for t in x["targets"]}
    for r in x["observations"]:
        r["label"]=0 if int(r["target_id"].split("-")[-1])<5 else 4
        r["available_at"]=(datetime.fromisoformat(targets[r["target_id"]]["target_end"].replace("Z","+00:00"))+timedelta(days=1)).isoformat().replace("+00:00","Z")
    if name=="B":
        def shift(t):return (datetime.fromisoformat(t.replace("Z","+00:00"))+timedelta(days=365)).isoformat().replace("+00:00","Z")
        for t in x["targets"]:
            t["target_id"]="B-"+t["target_id"]
            for k in ("origin","target_start","target_end"):t[k]=shift(t[k])
        for r in x["observations"]:r["target_id"]="B-"+r["target_id"];r["available_at"]=shift(r["available_at"])
        x["reconciled_at"]=shift(x["reconciled_at"])
    x["provenance"]["source_url"]="https://example.invalid/"+name
    d=x["targets"][0]["target_definition"]
    raw=(name+" explicit simulated fixture records").encode();path=root/(name+".csv");path.write_bytes(raw)
    prov=x["provenance"]
    record=seal_source({"semantics":{"source_family":name,"dataset_id":name,"cohort_id":"fixture","target_definition":d,
            "units":"count","timezone":prov["timezone"],"revision_policy":"fixture", "availability_basis":prov["availability_basis"],
            "frequency":"daily","transformation_id":"fixture-v1"},"source_url":prov["source_url"],"license":prov["license"],
            "snapshot_sha256":sha256(raw).hexdigest(),"snapshot_bytes":len(raw),"format":"CSV","adapter":"fixture",
            "published_at":None,"availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":"synthetic test only",
            "retention":"ALLOWED"})
    b=source_binding(x,source_url=prov["source_url"],license=prov["license"],raw_path=path,raw_sha256=record["snapshot_sha256"],
            raw_size=len(raw),reference="synthetic test only",registry_record=record)
    return x,b,path

class TestV2(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.q=self.root/"batch.sqlite"
        self.a,self.s,self.raw=fixture(self.root,"A",["recent","development_recent"])
        b,bs,_=fixture(self.root,"B",["recent"])
        self.transfer={"source_url":"https://example.invalid/B","definition":self.a["targets"][0]["target_definition"],
                       "shapes":v._shape(self.a)[3],"series_id":"count","origin_start":b["targets"][0]["origin"],"target_end":b["targets"][-1]["target_end"],
                       "target_count":len(b["targets"]),"origin_step_seconds":86400,"target_start_offset_seconds":3600,"target_width_seconds":82800,"availability_lag_seconds":86400,"revision_id":"r1","expected_semantics":bs["registry_record"]["semantics"],
                       "preregistration_ref":"synthetic pretest","minimum_pairs":1,"min_improvement":0}
        self.budget={"jobs":4,"fits":20000,"seconds":40};self.seconds={k:10 for k in v.JOBS}
    def tearDown(self):self.tmp.cleanup()
    def init(self):
        return v.initialize(self.q,self.a,self.s,memory_fixture(),transfer=self.transfer,budget=self.budget,job_seconds=self.seconds,raw_path=self.raw)
    def step(self,p):
        return v.run_next(self.q,expected_checkpoint_sha256=p["checkpoint_sha256"])
    def test_pause_pin_terminal_and_no_replay(self):
        p=self.init()
        with self.assertRaises(ValueError):v.run_next(self.q,expected_checkpoint_sha256="0"*64)
        first=self.step(p);self.assertIn("G1_BENCHMARK",first["receipts"])
        paused=v.pause(self.q,expected_checkpoint_sha256=first["checkpoint_sha256"]);before=self.q.read_bytes()
        self.assertEqual(self.step(paused),paused);self.assertEqual(before,self.q.read_bytes())
        resumed=v.resume(self.q,expected_checkpoint_sha256=paused["checkpoint_sha256"])
        g2=self.step(resumed);self.assertEqual(g2["status"],"WAIT_DATA")
        self.assertTrue(g2["hypothesis"]["development_only"])
        old=self.q.read_bytes();self.assertEqual(self.step(g2),g2);self.assertEqual(self.q.read_bytes(),old)
        if g2["status"]=="WAIT_DATA":
            b,s,raw=fixture(self.root,"B",[g2["hypothesis"]["candidate"]])
            with self.assertRaises(ValueError):v.attach_transfer(self.q,b,s,raw_path=raw,freeze_ref="fake",freeze_hypothesis_sha256=fingerprint(g2["hypothesis"]),expected_checkpoint_sha256=p["checkpoint_sha256"])
            with self.assertRaises(ValueError):v.attach_transfer(self.q,b,s,raw_path=raw,freeze_ref="https://github.com/fixture/repo/issues/1#issuecomment-2",freeze_hypothesis_sha256="0"*64,expected_checkpoint_sha256=g2["checkpoint_sha256"])
            # Replaying A catalog under B metadata must fail before START.
            replay=deepcopy(self.a); replay["config"]["candidates"]=[g2["hypothesis"]["candidate"]]; replay["provenance"]=b["provenance"]
            altered=deepcopy(s); altered["payload_sha256"]=fingerprint(replay)
            with self.assertRaises(ValueError):v.attach_transfer(self.q,replay,altered,raw_path=raw,freeze_ref="https://github.com/fixture/repo/issues/1#issuecomment-2",freeze_hypothesis_sha256=fingerprint(g2["hypothesis"]),expected_checkpoint_sha256=g2["checkpoint_sha256"])
            for mutation in ("start","end","availability"):
                q=deepcopy(b)
                if mutation=="availability":q["observations"][0]["available_at"]=q["targets"][0]["target_end"]
                else:
                    key="target_start" if mutation=="start" else "target_end"
                    q["targets"][0][key]=(datetime.fromisoformat(q["targets"][0][key].replace("Z","+00:00"))+timedelta(hours=2)).isoformat().replace("+00:00","Z")
                altered=deepcopy(s);altered["payload_sha256"]=fingerprint(q)
                with self.assertRaises(ValueError):v.attach_transfer(self.q,q,altered,raw_path=raw,freeze_ref="https://github.com/fixture/repo/issues/1#issuecomment-2",freeze_hypothesis_sha256=fingerprint(g2["hypothesis"]),expected_checkpoint_sha256=g2["checkpoint_sha256"])
            attached=v.attach_transfer(self.q,b,s,raw_path=raw,freeze_ref="https://github.com/fixture/repo/issues/1#issuecomment-2",freeze_hypothesis_sha256=fingerprint(g2["hypothesis"]),expected_checkpoint_sha256=g2["checkpoint_sha256"])
            end=self.step(self.step(attached))
            self.assertEqual(end["status"],"COMPLETE")
            self.assertFalse(end["formal_gate_advanced"])
    def test_budget_exhaustion(self):
        self.budget["fits"]=1;p=self.init();end=self.step(p)
        self.assertEqual(end["status"],"EXHAUSTED");self.assertEqual(end["reserved_jobs"],0)
    def test_interrupted_start_unknown(self):
        p=self.init()
        with patch.object(v,"run_v3",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):self.step(p)
        r=v.read_checkpoint(self.q);self.assertEqual(r["status"],"RUNNING")
        self.assertEqual(self.step(r),r)
        with patch.object(v.time,"time_ns",return_value=r["active_job"]["expiry_ns"]+1):
            end=v.resume(self.q,expected_checkpoint_sha256=r["checkpoint_sha256"])
        self.assertEqual(end["status"],"UNKNOWN");self.assertEqual(self.step(end),end)
    def test_bad_source_and_incompatible_transfer(self):
        self.raw.write_bytes(b"bad")
        with self.assertRaises(ValueError):self.init()
        t=deepcopy(self.transfer);t["source_url"]=self.s["source_url"]
        with self.assertRaises(ValueError):v.prepare(self.a,self.s,memory_fixture(),transfer=t,budget=self.budget,job_seconds=self.seconds)

