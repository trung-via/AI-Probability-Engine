import copy
from contextlib import closing
import hashlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from ape import research_supervisor_v1 as sup
from ape.algorithm_walk_v3 import demo_fixture
from ape.core import canonical_json, fingerprint, parse_json
from ape.research_memory import research_replay_key
from test_research_loop_v3 import memory_fixture


def payload_fixture():
    p=demo_fixture()
    p["targets"]=[t for t in p["targets"] if t["series_id"]=="binary" and t["horizon_seconds"]==86400]
    ids={t["target_id"] for t in p["targets"]}
    p["observations"]=[o for o in p["observations"] if o["target_id"] in ids]
    p["config"]["candidates"]=["exponential_smoothing"]
    return p


def proposal():
    return {"proposal_id":"supervisor-test","family":"BINARY","method":"exponential smoothing",
            "cohort":"synthetic fixture","novelty":"bounded engineering control",
            "material_novelty":True,"replay_of":None,"decision":"retain baseline if no edge",
            "cheap_test":"one bounded walk forward","information":2,"transfer":1,"cost":1}


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.q=Path(self.tmp.name)/"q.sqlite"
        self.payload=payload_fixture();self.memory=memory_fixture();self.prop=proposal()
        self.binding=sup.source_binding(self.payload,source_url=self.payload["provenance"]["source_url"],license=self.payload["provenance"]["license"])
        self.budget={"jobs":5,"fits":100,"seconds":50};self.times={k:10 for k in sup.HANDLERS}
    def tearDown(self):self.tmp.cleanup()
    def init(self,**kw):
        return sup.initialize_batch(self.q,self.payload,self.binding,self.memory,self.budget,self.times,self.prop,**kw)

    def test_closed_real_handler_chain_fixture_and_resume(self):
        first=self.init(); self.assertEqual(first["spent"],{"jobs":0,"fits":0,"seconds":0})
        one=sup.run_batch(self.q,step_limit=1);self.assertEqual(one["items"][0]["status"],"COMPLETED")
        self.assertEqual(sup.pause(self.q)["stop_reason"],"PAUSED")
        self.assertEqual(sup.run_batch(self.q)["stop_reason"],"PAUSED")
        sup.resume(self.q)
        end=sup.run_batch(self.q);self.assertEqual(end["stop_reason"],"NO_ELIGIBLE_WORK")
        self.assertEqual(end["spent"]["jobs"],5); r=sup.read_receipts(self.q)
        self.assertEqual([x["handler"] for x in r],list(sup.HANDLERS))
        self.assertEqual(r[3]["parent_receipt_ids"],[r[2]["receipt_id"]])
        self.assertEqual(r[3]["mode"],sup._mode(r[2]["result"]))
        self.assertEqual(r[4]["result"]["observation"],r[3]["result"])
        self.assertFalse(r[4]["result"]["receipt"]["formal_gate_advanced"])
        old=self.q.read_bytes();self.assertEqual(sup.run_batch(self.q),end)
        self.assertEqual(self.q.read_bytes(),old)
        with self.assertRaises(ValueError):self.init(require_new=True)

    def test_concurrent_live_lease_not_recovered(self):
        self.init();began=Event();release=Event();calls=[]
        actual=sup._execute
        def block(p,s,j):
            calls.append(j["handler"]);began.set()
            if not release.wait(15):raise RuntimeError("wait")
            return actual(p,s,j)
        with patch.object(sup,"_execute",side_effect=block):
            with ThreadPoolExecutor(max_workers=1) as ex:
                f=ex.submit(sup.run_batch,self.q,step_limit=1)
                try:
                    self.assertTrue(began.wait(10)); before=sup.read_checkpoint(self.q)
                    self.assertEqual(sup.run_batch(self.q),before)
                    self.assertEqual(sup.resume(self.q),before)
                    self.assertEqual(sup.pause(self.q)["stop_reason"],"PAUSED")
                finally:release.set()
                end=f.result(15)
        self.assertEqual(calls,["VERIFY_DATA"]);self.assertEqual(end["items"][0]["status"],"COMPLETED")

    def test_interrupt_expired_no_replay_or_refund(self):
        self.init()
        with patch.object(sup,"_execute",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):sup.run_batch(self.q)
        start=sup.read_checkpoint(self.q);self.assertEqual(start["items"][0]["status"],"STARTED")
        self.assertEqual(sup.resume(self.q),start)
        with patch.object(sup,"_now_ns",return_value=start["lease"]["expires_ns"]+1):
            end=sup.resume(self.q)
        self.assertEqual(end["stop_reason"],"UNKNOWN_EFFECT_REQUIRES_RECONCILIATION")
        self.assertEqual(end["spent"],start["spent"])
        with patch.object(sup,"_execute") as execute:
            self.assertEqual(sup.run_batch(self.q),end);execute.assert_not_called()

    def test_budget_and_scope(self):
        self.budget["fits"]=0;self.init()
        end=sup.run_batch(self.q);self.assertEqual(end["stop_reason"],"BUDGET_EXHAUSTED")
        self.assertEqual(end["spent"],{"jobs":2,"fits":0,"seconds":20})
        with self.assertRaises(ValueError):self.init(scope="EXTERNAL")
        self.assertEqual(sup.read_checkpoint(self.q),end)

    def test_duplicate_explicit_reference(self):
        rec=self.memory["records"][0]
        self.prop.update({k:rec[k] for k in ("family","method","cohort")})
        self.prop.update(material_novelty=False,replay_of={"research_id":rec["research_id"],"replay_key":research_replay_key(self.memory,rec["research_id"])})
        end=self.init();self.assertEqual(end["stop_reason"],"DUPLICATE_REVIEW_ONLY")
        self.assertEqual(sup.run_batch(self.q),end)

    def test_no_novelty_and_train_only_profile(self):
        p=sup.prepare_batch(self.payload,self.binding,self.memory,self.budget,self.times,self.prop)
        profile=sup._profile(p)
        alt=copy.deepcopy(self.payload)
        later={t["target_id"] for t in alt["targets"] if t["origin"]>=profile["boundary"]}
        for row in alt["observations"]:
            if row["target_id"] in later and row["label"] is not None:row["label"]=1-row["label"]
        binding=sup.source_binding(alt,source_url=alt["provenance"]["source_url"],license=alt["provenance"]["license"])
        q=sup.prepare_batch(alt,binding,self.memory,self.budget,self.times,self.prop)
        self.assertEqual(sup._profile(q),profile)
        self.prop["material_novelty"]=False
        end=self.init();self.assertEqual(end["stop_reason"],"NO_MATERIAL_NOVELTY_REVIEW_ONLY")
        self.assertEqual(sup.run_batch(self.q),end)
    def test_malformed_or_changed_payload_and_raw(self):
        self.payload["config"]["candidates"]=["recent"]
        with self.assertRaises(ValueError):self.init()
        self.assertFalse(self.q.exists())
        p=Path(self.tmp.name)/"raw";p.write_bytes(b"authorized test fixture bytes")
        rec=self._public_fixture(p);self.binding=self._bind_public(p,rec);p.write_bytes(b"changed")
        with self.assertRaises(ValueError):self.init(raw_path=p)
        self.assertFalse(self.q.exists())

    def test_forged_score_resealed_rejected(self):
        self.init();sup.run_batch(self.q,step_limit=2)
        plan,state,job,lease=sup._reserve(self.q)
        result=sup.run_v3(plan["payload"])
        result["paired_rows"][0]["candidate_loss"]=123
        result["run_sha256"]=fingerprint({k:v for k,v in result.items() if k!="run_sha256"})
        with self.assertRaises(ValueError):sup._validate_benchmark(plan,result)
        sup._finish(self.q,job,lease,result,1)
        self.assertEqual(sup.read_checkpoint(self.q)["stop_reason"],"UNKNOWN_EFFECT_REQUIRES_RECONCILIATION")

    def test_event_chain_tamper(self):
        self.init();sup.run_batch(self.q,step_limit=1)
        with closing(sqlite3.connect(self.q)) as c,c:
            row=c.execute("SELECT payload FROM loop_events WHERE seq=2").fetchone()
            e=parse_json(row[0]);e["data"]["child"]["mode"]="INVENTED"
            c.execute("UPDATE loop_events SET payload=?,digest=? WHERE seq=2",(canonical_json(e),fingerprint(e)))
        with self.assertRaises(ValueError):sup.read_checkpoint(self.q)

    def _public_fixture(self,raw,*,verification="RETROSPECTIVE_PROXY",retention="ALLOWED",license="fixture declared license",basis="fixture explicit retrospective proxy",ref="fixture only"):
        from ape.source_registry_v1 import seal_source
        self.payload["provenance"].update(source_url="https://example.invalid/unit",license=license,availability_basis=basis)
        prov=self.payload["provenance"]
        return seal_source({"source_url":prov["source_url"],"license":prov["license"],
          "snapshot_sha256":hashlib.sha256(raw.read_bytes()).hexdigest(),"snapshot_bytes":raw.stat().st_size,
          "format":"fixture","adapter":"unit","published_at":None,"availability_verification":verification,
          "availability_evidence_ref":ref,"retention":retention,"semantics":{"source_family":"fixture",
           "dataset_id":"fixture","cohort_id":"fixture","target_definition":self.payload["targets"][0]["target_definition"],
           "units":"binary","timezone":prov["timezone"],"revision_policy":"fixture","availability_basis":basis,
           "frequency":"daily","transformation_id":"fixture"}})

    def _bind_public(self,raw,record):
        p=self.payload["provenance"]
        return sup.source_binding(self.payload,source_url=p["source_url"],license=p["license"],
            raw_path=raw,raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),raw_size=raw.stat().st_size,
            reference="unit fixture only",registry_record=record)

    def test_public_batch_external_checkpoint_pin(self):
        raw=Path(self.tmp.name)/"public-test";raw.write_bytes(b"local unit control")
        rec=self._public_fixture(raw);self.binding=self._bind_public(raw,rec)
        start=self.init(raw_path=raw)
        for action in (sup.run_batch,sup.pause,sup.resume):
            with self.assertRaises(ValueError):action(self.q)
            with self.assertRaises(ValueError):action(self.q,expected_checkpoint_sha256="0"*64)
        self.assertEqual(start,sup.read_checkpoint(self.q))
        one=sup.run_batch(self.q,step_limit=1,expected_checkpoint_sha256=start["checkpoint_sha256"])
        with self.assertRaises(ValueError):sup.run_batch(self.q,expected_checkpoint_sha256=start["checkpoint_sha256"])
        self.assertEqual(one,sup.read_checkpoint(self.q))
        with self.assertRaises(ValueError):sup.verify_pinned_receipts(self.q,expected_checkpoint_sha256=one["checkpoint_sha256"],expected_decision_sha256="0"*64,expected_run_sha256="0"*64)

    def test_public_unknown_authority_refused_before_start(self):
        raw=Path(self.tmp.name)/"raw";raw.write_bytes(b"arbitrary fixture bytes")
        self.payload["provenance"].update(source_url="https://example.invalid/disguised",license="UNKNOWN",availability_basis="UNKNOWN")
        with self.assertRaises(ValueError):self._bind_public(raw,None)
        # Caller bypassing source_binding cannot evade initialization check.
        self.binding={"mode":"PUBLIC_HISTORICAL_LOCAL_BYTES_CHECKED_AT_INIT_NOT_REMOTE_AUTHENTICATED",
                      "source_url":self.payload["provenance"]["source_url"],"license":"UNKNOWN",
                      "raw_sha256":hashlib.sha256(raw.read_bytes()).hexdigest(),"raw_size":raw.stat().st_size,
                      "reference":"arbitrary","payload_sha256":fingerprint(self.payload),"registry_record":None}
        with self.assertRaises(ValueError):self.init(raw_path=raw)
        self.assertFalse(self.q.exists())
        rec=self._public_fixture(raw,verification="UNKNOWN",basis="UNKNOWN",ref=None)
        with self.assertRaises(ValueError):self._bind_public(raw,rec)
        rec=self._public_fixture(raw,retention="PROHIBITED")
        with self.assertRaises(ValueError):self._bind_public(raw,rec)
        rec=self._public_fixture(raw,license="unknown",retention="UNKNOWN")
        with self.assertRaises(ValueError):self._bind_public(raw,rec)
        rec=self._public_fixture(raw,ref=None)
        with self.assertRaises(ValueError):self._bind_public(raw,rec)
        rec=self._public_fixture(raw)
        with self.assertRaises(ValueError):self._bind_public(raw,None)
        self.assertFalse(self.q.exists())

    def test_bf_source_decision_and_historical_readonly_binding(self):
        from ape.source_registry_v1 import seal_source
        raw=Path(self.tmp.name)/"public-bf-test";raw.write_bytes(b"unit fixture bytes")
        rec=self._public_fixture(raw);self.binding=self._bind_public(raw,rec)
        start=self.init(raw_path=raw)
        end=sup.run_batch(self.q,expected_checkpoint_sha256=start["checkpoint_sha256"])
        self.assertEqual(end["stop_reason"],"NO_ELIGIBLE_WORK")
        kwargs={"expected_checkpoint_sha256":end["checkpoint_sha256"],"expected_decision_sha256":end["profile_decision_sha256"],"expected_run_sha256":end["benchmark_run_sha256"]}
        got=sup.verify_pinned_receipts(self.q,**kwargs)
        self.assertEqual(got["scope"],"MATCHES_CALLER_SUPPLIED_PINS_NOT_TIME_ATTESTATION")
        with self.assertRaises(ValueError):sup.verify_pinned_receipts(self.q,**dict(kwargs,expected_decision_sha256="0"*64))
        old=self.q.read_bytes();old_sha=hashlib.sha256(old).hexdigest();old_code=sup.code_fingerprint()
        with patch.object(sup,"code_fingerprint",return_value="0"*64),patch.object(sup,"run_v3") as fit:
            for action in (sup.run_batch,sup.pause,sup.resume):
                with self.assertRaises(ValueError):action(self.q,expected_checkpoint_sha256=end["checkpoint_sha256"])
            with self.assertRaises(ValueError):sup.read_checkpoint(self.q)
            with self.assertRaises(ValueError):sup.verify_pinned_receipts(self.q,**kwargs,expected_historical_code_sha256=old_code)
            with self.assertRaises(ValueError):sup.verify_pinned_receipts(self.q,**kwargs,expected_historical_code_sha256=old_code,expected_historical_ledger_sha256="0"*64)
            proof=sup.verify_pinned_receipts(self.q,**kwargs,expected_historical_code_sha256=old_code,expected_historical_ledger_sha256=old_sha)
            self.assertEqual(proof["historical_code_sha256"],old_code);fit.assert_not_called()
        self.assertEqual(self.q.read_bytes(),old)
        bad={k:v for k,v in rec.items() if k not in ("version","semantic_sha256","evidence_scope","record_sha256")}
        bad["snapshot_sha256"]="a"*64
        self.binding["registry_record"]=seal_source(bad)
        with self.assertRaises(ValueError):sup.prepare_batch(self.payload,self.binding,self.memory,self.budget,self.times,self.prop)
        bad["snapshot_sha256"]=rec["snapshot_sha256"];bad["semantics"]={**bad["semantics"],"target_definition":"different target"}
        self.binding["registry_record"]=seal_source(bad)
        with self.assertRaises(ValueError):sup.prepare_batch(self.payload,self.binding,self.memory,self.budget,self.times,self.prop)

    def test_cooperative_timeout_no_replay(self):
        self.init();p,s,j,l=sup._reserve(self.q)
        sup._finish(self.q,j,l,sup._source_report(p),j["seconds"]*1000+1)
        end=sup.read_checkpoint(self.q)
        self.assertEqual(end["unknown_reason"],"COOPERATIVE_TIME_CAP_EXCEEDED_NO_REPLAY")
        self.assertEqual(sup.run_batch(self.q),end)


if __name__=="__main__":unittest.main()