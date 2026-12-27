"""Explicit synthetic technical tests; no real source/score or old ledger."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
from hashlib import sha256
from ape import research_supervisor_v2 as v
from ape import research_benchmark_jobs_v1 as tech
from ape.algorithm_walk_v3 import demo_fixture
from ape.core import fingerprint
from ape.research_supervisor_v1 import source_binding
from ape.source_registry_v1 import seal_source,RECORD
import test_research_supervisor_v2 as old

def technical_fixture(root,name,candidates,dependencies=()):
    p=demo_fixture();p["targets"]=[t for t in p["targets"] if t["series_id"]==name]
    ids={t["target_id"] for t in p["targets"]};p["observations"]=[o for o in p["observations"] if o["target_id"] in ids]
    p["config"]["candidates"]=candidates
    p["provenance"]["source_url"]="https://example.invalid/"+name
    raw=("synthetic "+name+" data").encode();path=root/(name+".csv");path.write_bytes(raw);prov=p["provenance"]
    r=seal_source({"semantics":{"source_family":"synthetic fixture","dataset_id":name,"cohort_id":"test","target_definition":p["targets"][0]["target_definition"],
       "units":name,"timezone":prov["timezone"],"revision_policy":"fixture","availability_basis":prov["availability_basis"],
       "frequency":"daily","transformation_id":"fixture-v1"},"source_url":prov["source_url"],"license":prov["license"],
       "snapshot_sha256":sha256(raw).hexdigest(),"snapshot_bytes":len(raw),"format":"CSV","adapter":"fixture",
       "published_at":None,"availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":"synthetic test only","retention":"ALLOWED"})
    b=source_binding(p,source_url=prov["source_url"],license=prov["license"],raw_path=path,raw_sha256=r["snapshot_sha256"],raw_size=len(raw),reference="synthetic test",registry_record=r)
    return {"name":name,"payload":p,"source":b,"seconds":20,"dependencies":list(dependencies),"scope":"SYNTHETIC_FIXTURE"},path

class TechnicalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.q=self.root/"batch.sqlite"
        pairs=[technical_fixture(self.root,"binary",["recent","binary_logistic_trend"]),technical_fixture(self.root,"count",["poisson_bounded","nb_bounded"]),
               technical_fixture(self.root,"quantile",["recent","gaussian_quantiles"],("binary",))]
        self.items=[x for x,_ in pairs];self.raw={x["name"]:p for x,p in pairs};self.budget={"jobs":3,"fits":1000,"seconds":60}
    def tearDown(self):self.tmp.cleanup()
    def init(self):return v.initialize_technical(self.q,self.items,self.budget,raw_paths=self.raw)
    def step(self,c,resource=None):return v.run_next(self.q,expected_checkpoint_sha256=c["checkpoint_sha256"],resource_observation=resource)
    def test_mixed_actual_v3_single_lease_and_wait(self):
        p=self.init()
        zero={"available_workers":0,"sampled_free_memory_bytes":None,"observation_ref":"synthetic occupied worker"}
        wait=self.step(p,zero);self.assertEqual(wait["status"],"WAIT_RESOURCE");self.assertEqual(wait["reserved_jobs"],0)
        raw=self.q.read_bytes();self.assertEqual(wait,self.step(wait,zero));self.assertEqual(raw,self.q.read_bytes())
        ready={"available_workers":1,"sampled_free_memory_bytes":None,"observation_ref":"synthetic worker free"}
        one=self.step(wait,ready);self.assertEqual(one["reserved_jobs"],1);self.assertFalse(one["hard_os_cap"])
        paused=v.pause(self.q,expected_checkpoint_sha256=one["checkpoint_sha256"])
        self.assertEqual(self.step(paused),paused)
        resumed=v.resume(self.q,expected_checkpoint_sha256=paused["checkpoint_sha256"])
        end=self.step(self.step(resumed));self.assertEqual(end["status"],"COMPLETE")
        self.assertGreater(end["actual_fits_completed"],0);self.assertEqual(end["reserved_jobs"],3)
        reports=[r["result"] for r in v.read_receipts(self.q).values()]
        kinds={t["representation"] for r in reports for t in r["paired_rows"]}
        self.assertEqual(kinds,{"binary","count","quantile"})
        self.assertEqual({t["horizon_seconds"] for r in reports for t in r["paired_rows"] if t["representation"]=="binary"},{86400,172800})
        self.assertTrue(all(r["comparison_groups"] for r in reports))
        raw=self.q.read_bytes();self.assertEqual(end,self.step(end));self.assertEqual(raw,self.q.read_bytes())
    def test_unknown_isolates_independent_jobs(self):
        p=self.init()
        with patch.object(v,"run_v3",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):self.step(p)
        r=v.read_checkpoint(self.q);self.assertEqual(r["status"],"RUNNING")
        self.assertEqual(r,self.step(r))
        with patch.object(v.time,"time_ns",return_value=r["active_job"]["expiry_ns"]+1):
            unk=v.resume(self.q,expected_checkpoint_sha256=r["checkpoint_sha256"])
        self.assertEqual(len(unk["failures"]),1);self.assertEqual(unk["status"],"READY")
        end=self.step(unk);self.assertEqual(end["status"],"PARTIAL");self.assertEqual(len(end["receipts"]),1);self.assertEqual(end["reserved_jobs"],2)
    def test_wrong_raw_scope_duplicate_and_budget(self):
        bad=deepcopy(self.items);bad[0]["scope"]="PUBLIC_HISTORICAL"
        with self.assertRaises(ValueError):tech.prepare_jobs(bad,self.budget)
        dup=deepcopy(self.items);dup[1]=deepcopy(dup[0]);dup[1]["name"]="duplicate"
        with self.assertRaises(ValueError):tech.prepare_jobs(dup,self.budget)
        # Re-sealed provenance, ids, roster permutation and a job name must
        # not turn the same scientific fit into a distinct runnable intent.
        alias=deepcopy(self.items[0]);alias["name"]="alias";alias["seconds"]=19
        alias["payload"]["provenance"]["source_url"]="https://example.invalid/alias"
        for t in alias["payload"]["targets"]:t["target_id"]="alias-"+t["target_id"]
        for r in alias["payload"]["observations"]:r["target_id"]="alias-"+r["target_id"];r["revision_id"]="alias-"+r["revision_id"]
        alias["payload"]["config"]["candidates"].reverse()
        b=alias["source"];r={k:b["registry_record"][k] for k in RECORD};r["source_url"]=alias["payload"]["provenance"]["source_url"]
        b["source_url"]=r["source_url"];b["payload_sha256"]=fingerprint(alias["payload"]);b["registry_record"]=seal_source(r)
        with self.assertRaises(ValueError):tech.prepare_jobs([self.items[0],alias],self.budget)
        alias["payload"]["config"]["candidates"]=["recent"];b["payload_sha256"]=fingerprint(alias["payload"])
        self.assertEqual(len(tech.prepare_jobs([self.items[0],alias],self.budget)["jobs"]),2)
        self.budget["fits"]=1;p=self.init();self.assertEqual(p["status"],"EXHAUSTED");self.assertEqual(p["reserved_jobs"],0)

class AmendmentTests(unittest.TestCase):
    def setUp(self):
        self.case=old.TestV2();self.case.setUp();self.q=self.case.q
    def tearDown(self):self.case.tearDown()
    def prepare(self,amendable):
        c=self.case
        if amendable:
            c.transfer["expected_semantics"]["transformation_id"]="1"*64
            c.transfer["expected_source_license"]=c.s["license"]
            c.transfer["expected_availability_verification"]="RETROSPECTIVE_PROXY"
        p=v.initialize(c.q,c.a,c.s,old.memory_fixture(),transfer=c.transfer,budget=c.budget,job_seconds=c.seconds,raw_path=c.raw,allow_transform_amendment=amendable)
        g2=c.step(c.step(p));self.assertEqual(g2["status"],"WAIT_DATA")
        return g2
    def test_strict_old_manifest_refuses_amendment(self):
        g2=self.prepare(False)
        with self.assertRaises(ValueError):v.amend_transfer(self.q,{},expected_checkpoint_sha256=g2["checkpoint_sha256"])
    def test_new_amendment_actual_benchmark_and_exact_pins(self):
        c=self.case;g2=self.prepare(True);candidate=g2["hypothesis"]["candidate"]
        b,s,raw=old.fixture(c.root,"B",[candidate])
        r={k:s["registry_record"][k] for k in RECORD};r["semantics"]={**r["semantics"],"transformation_id":"2"*64}
        s["registry_record"]=seal_source(r)
        value={"original_raw_sha256":s["raw_sha256"],"old_transform_id":"1"*64,"new_transform_id":"2"*64,
               "corrected_source_sha256":fingerprint(s),"corrected_payload_sha256":fingerprint(b),"freeze_checkpoint_sha256":g2["checkpoint_sha256"],"hypothesis_sha256":fingerprint(g2["hypothesis"]),
               "equivalence_witness_sha256":"3"*64,"equivalence_witness_ref":"https://github.com/fixture/repo/issues/1#issuecomment-10",
               "amendment_ref":"https://github.com/fixture/repo/issues/1#issuecomment-11"}
        wrong={**value,"hypothesis_sha256":"0"*64}
        with self.assertRaises(ValueError):v.amend_transfer(self.q,wrong,expected_checkpoint_sha256=g2["checkpoint_sha256"])
        amend=v.amend_transfer(self.q,value,expected_checkpoint_sha256=g2["checkpoint_sha256"])
        self.assertEqual(amend["transfer_amendment"],value)
        with self.assertRaises(ValueError):v.amend_transfer(self.q,value,expected_checkpoint_sha256=amend["checkpoint_sha256"])
        args={"raw_path":raw,"freeze_ref":"https://github.com/fixture/repo/issues/1#issuecomment-2","freeze_hypothesis_sha256":value["hypothesis_sha256"],
             "expected_checkpoint_sha256":amend["checkpoint_sha256"],"freeze_checkpoint_sha256":g2["checkpoint_sha256"]}
        forged=deepcopy(b);forged["observations"][0]["label"]=1;changed=deepcopy(s);changed["payload_sha256"]=fingerprint(forged)
        with self.assertRaises(ValueError):v.attach_transfer(self.q,forged,changed,**args)
        attached=v.attach_transfer(self.q,b,s,**args)
        end=c.step(c.step(attached));self.assertEqual(end["status"],"COMPLETE");self.assertEqual(end["reserved_jobs"],4)
