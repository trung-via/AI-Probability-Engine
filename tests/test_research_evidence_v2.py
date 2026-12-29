import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from ape.core import canonical_json,fingerprint
from ape.versioned_evidence import VersionRecord
from ape.expert_ensemble_v1 import OfflineExpertEnsemble
from ape.ape2_benchmark import freeze_predictions,evaluate_frozen
from ape.ape2_diagnostics import triptych
from ape.research_evidence_v2 import project_research_evidence, SCHEMA, MANIFEST
from ape.historical_evidence import read_research_evidence_bundle
from ape.research_console_v2 import main

def fixture():
    source="Synthetic";series="fixture";site="test-site"
    key=(source,series,site,"2024-01-01T00:00:00Z","2024-01-01T00:00:00Z")
    records=[]
    for i,date in enumerate(("2024-01-02T00:00:00Z","2024-01-05T00:00:00Z")):
        r=VersionRecord(source=source,series=series,site=site,event_time=key[3],valid_time=key[4],
            issued_at=None,published_at=date,first_seen_at=date,revision_id=str(i),supersedes=str(i-1) if i else None,
            content_hash=fingerprint(i),evidence_ref="urn:synthetic:fixture",availability_status="VERIFIED",
            unit="count",kind="OBSERVATION",value=3+i,label_mature_at=None)
        records.append(asdict(r)|{"record_fingerprint":r.fingerprint})
    e=OfflineExpertEnsemble(["E01","E02"],"E01",2.0,.1)
    e.predict("P01","2024-01-01T00:00:00Z","2024-01-02T00:00:00Z",{"E01":.2,"E02":.8})
    e.receive({"prediction_id":"P01","label_version":"v1","supersedes":None,"available_at":"2024-01-04T00:00:00Z","value":1},"2024-01-04T01:00:00Z")
    e.predict("P02","2024-01-05T00:00:00Z","2024-01-06T00:00:00Z",{"E01":.5,"E02":None})
    cp=e.checkpoint()
    task=dict(task_id="fixture",event_definition="synthetic binary",scope="SYNTHETIC_FIXTURE",
              horizon_seconds=86400,label_policy="first",label_version_policy="FIRST_OBSERVED",arms=["C","B"],baseline="C",
              split_start="2024-01-01T00:00:00Z",split_end="2024-01-03T00:00:00Z",holdout_groups=["g"],known_ahead_features=[],
              block_length=1,replicates=10,seed=1,epsilon=1e-12)
    rows=[dict(event_id=f"e{i}",entity="e",source_group="g",origin=f"2024-01-0{i+1}T00:00:00Z",
               cutoff=f"2024-01-0{i+1}T00:00:00Z",target_end=f"2024-01-0{i+2}T00:00:00Z",
               source_sha=fingerprint(i),source_status="SYNTHETIC",features=[],p={"C":.4,"B":.2 if i==0 else .8}) for i in (0,1)]
    frozen=freeze_predictions(task,rows,frozen_at="2024-01-04T00:00:00Z")
    labels=[dict(event_id=f"e{i}",y=i,available_at="2024-01-05T00:00:00Z",version_sha=fingerprint(i)) for i in (0,1)]
    released="2024-01-06T00:00:00Z"
    report=evaluate_frozen(frozen,frozen["prediction_sha256"],labels,released_at=released)
    ds={g:{a:triptych([row["p"][a] for row in rows],[0,1],thresholds=[0,.5,1],epsilon=1e-12) for a in ("C","B")} for g in ("g","all")}
    return {"schema":SCHEMA,"as_of":"2024-02-01T00:00:00Z","versioned":{"records":records,"queries":[
         {"key":list(key),"cutoff":date} for date in ("2024-01-01T00:00:00Z","2024-01-03T00:00:00Z","2024-01-06T00:00:00Z")],"conditional_queries":[]},
         "ensemble":{"scope":"SYNTHETIC_FIXTURE","checkpoint":cp,"checkpoint_sha256":cp["sha256"],
            "cutoffs":["2024-01-04T01:00:00Z","2024-01-06T00:00:00Z"]},
         "benchmark":{"manifest":frozen,"prediction_sha256":frozen["prediction_sha256"],"labels":labels,"released_at":released,
            "report_sha256":report["report_sha256"],"diagnostics_sha256":fingerprint(ds),"thresholds":[0,.5,1],"alert_threshold":.5},
         "worksheet":None,"source_receipts":[{"lane":"fixture","artifact_sha256":fingerprint("fixture"),"description":"test only"}]}

class ResearchEvidenceV2Tests(unittest.TestCase):
    def test_actual_projection_and_missing(self):
        w=fixture()
        x=project_research_evidence(w)
        self.assertEqual(x["versioned"]["record_counts"],{"VERIFIED":2})
        self.assertEqual([q["queries"]["AS_PUBLISHED"]["record"]["value"] if q["queries"]["AS_PUBLISHED"]["record"] else None for q in x["versioned"]["queries"]],[None,3,4])
        self.assertEqual(x["versioned"]["independently_verified_records"],0)
        self.assertEqual([q["scores_first_observed"]["matched"] for q in x["ensemble"]["views"]],[0,1])
        self.assertEqual([len(q["weight_trace_first_observed"]["trace"]) for q in x["ensemble"]["views"]],[0,1])
        self.assertTrue(x["ensemble"]["checkpoint_restored_exact"])
        self.assertEqual(x["benchmark"]["report"]["complete_case"],2)
        self.assertEqual(x["benchmark"]["diagnostics"]["all"]["C"]["no_alert"]["FN"],1)
        self.assertEqual(x["benchmark"]["threshold_alerts"]["all"]["B"]["TP"],1)
        self.assertFalse(x["probability_issued"]);self.assertFalse(x["job_created"])
        q=deepcopy(w["versioned"]["queries"][-1]);q["key"][1]="missing"
        w["versioned"]["queries"].append(q)
        x=project_research_evidence(w)
        self.assertEqual(x["versioned"]["queries"][-1]["queries"]["LATEST_REVISED"]["reason"],"NO_RECORD")

    def test_conditional_proxy_never_strict(self):
        w=fixture()
        for i,row in enumerate(w["versioned"]["records"]):
            r=VersionRecord(**{k:("PROXY" if k=="availability_status" else v) for k,v in row.items() if k!="record_fingerprint"})
            w["versioned"]["records"][i]=asdict(r)|{"record_fingerprint":r.fingerprint}
        w["versioned"]["conditional_queries"]=[dict(q,assumption="ASSUME_CURRENT_VALUE_UNCHANGED_SINCE_DECLARED_PUBLICATION")
                                                 for q in w["versioned"]["queries"]]
        view=project_research_evidence(w)["versioned"]
        self.assertTrue(all(q["queries"]["AS_PUBLISHED"]["record"] is None for q in view["queries"]))
        self.assertEqual([x["value"] for x in view["conditional_publication_sensitivity"]],[None,3,4])
        self.assertTrue(all(not x["usable_as_strict_pit"] and not x["eligible_for_as_of"] for x in view["conditional_publication_sensitivity"]))

    def test_resealed_mutations(self):
        w=fixture()
        cases=[]
        for field in ("report_sha256","diagnostics_sha256","prediction_sha256"):
            bad=deepcopy(w);bad["benchmark"][field]="f"*64;cases.append(bad)
        bad=deepcopy(w);bad["versioned"]["records"][0]["value"]=100;cases.append(bad)
        bad=deepcopy(w);bad["ensemble"]["checkpoint"]["journal"]["events"][0]["prediction"]["issued_probabilities"]["C"]=.9;cases.append(bad)
        bad=deepcopy(w);bad["benchmark"]["labels"][0]["available_at"]="2030-01-01T00:00:00Z";cases.append(bad)
        bad=deepcopy(w);bad["benchmark"]["labels"][0]["available_at"]="2024-01-01T00:00:00Z";cases.append(bad)
        bad=deepcopy(w);bad["ensemble"]["cutoffs"].append("2030-01-01T00:00:00Z");cases.append(bad)
        bad=deepcopy(w);bad["as_of"]="2030-01-01T00:00:00Z";cases.append(bad)
        bad=deepcopy(w);bad["versioned"]["queries"][0]["cutoff"]="2030-01-01T00:00:00Z";cases.append(bad)
        bad=deepcopy(w);bad["versioned"]["records"].append(bad["versioned"]["records"][0]);cases.append(bad)
        for i,obj in enumerate(cases):
            with self.subTest(i=i),self.assertRaises(ValueError):project_research_evidence(obj)

    def test_empty_complete_case_still_validates_threshold_grid(self):
        w=fixture()
        b=w["benchmark"]
        b["labels"]=[]
        report=evaluate_frozen(b["manifest"],b["prediction_sha256"],[],released_at=b["released_at"])
        b["report_sha256"]=report["report_sha256"]
        b["diagnostics_sha256"]=fingerprint({})
        valid=project_research_evidence(w)["benchmark"]
        self.assertEqual(valid["report"]["complete_case"],0)
        self.assertEqual(valid["report"]["missing_labels"],2)
        self.assertEqual(valid["diagnostics"],{})
        self.assertEqual(valid["threshold_alerts"],{})
        self.assertEqual(valid["complete_case_rows"],[])
        # Independently reseal the local table/manifest for every mutant.
        # A valid SHA/still-empty report and diagnostics cannot license a bad grid.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);m=root/"manifest.json";t=root/"table.json"
            def read(obj):
                raw=canonical_json(obj).encode();t.write_bytes(raw)
                mraw=canonical_json({"schema":MANIFEST,"table_bytes":len(raw),
                                      "table_sha256":sha256(raw).hexdigest()}).encode()
                m.write_bytes(mraw)
                return read_research_evidence_bundle(m,sha256(mraw).hexdigest(),t)
            self.assertEqual(read(w)["benchmark"]["diagnostics"],{})
            for grid in (None,{},[0,2],[],[.5,0],[.5,.5],[True],list(range(101)),[".5"],[-.01]):
                bad=deepcopy(w);bad["benchmark"]["thresholds"]=grid
                with self.subTest(grid=grid),self.assertRaisesRegex(ValueError,"thresholds"):
                    read(bad)
            for grid in ([0],[.5],[0,.25,.5,1], [i/100 for i in range(100)]):
                good=deepcopy(w);good["benchmark"]["thresholds"]=grid
                self.assertEqual(read(good)["benchmark"]["diagnostics"],{})
        bad=deepcopy(w);bad["benchmark"]["thresholds"]=[float("nan")]
        with self.assertRaisesRegex(ValueError,"thresholds"):
            project_research_evidence(bad)

    def test_cli_parity_tampered_and_exclusive(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);m=root/"manifest.json";t=root/"table.json"
            raw=canonical_json(fixture()).encode();t.write_bytes(raw)
            mraw=canonical_json({"schema":MANIFEST,"table_bytes":len(raw),"table_sha256":sha256(raw).hexdigest()}).encode();m.write_bytes(mraw)
            pin=sha256(mraw).hexdigest()
            args=["--ape2-manifest",str(m),"--ape2-table",str(t),"--ape2-pin",pin,"--ape2-cli"]
            expected=read_research_evidence_bundle(m,pin,t)
            before={p.name:p.read_bytes() for p in root.iterdir()}
            out=io.StringIO()
            with redirect_stdout(out):main(args)
            self.assertEqual(json.loads(out.getvalue()),json.loads(canonical_json(expected)))
            self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})
            for conflict in (["--bundle-cli"],["--job-dir",str(root/"jobs")],["--question","x"],["--result-out",str(root/"out")],["--mode","research"]):
                with self.subTest(conflict=conflict),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(args+conflict)
            t.write_bytes(raw.replace(b"test-site",b"fail-site",1))
            self.assertEqual(len(t.read_bytes()),len(raw))
            with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(args)
            self.assertEqual({p.name for p in root.iterdir()},{"manifest.json","table.json"})

if __name__=="__main__":
    unittest.main()
