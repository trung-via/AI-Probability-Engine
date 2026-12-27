import copy
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

from ape.core import fingerprint, canonical_json
from ape.forecast_contract import (spec, target, outcome, distribution, seal_prediction, verify_prediction)
from ape.model_registry import registry, fit_candidate, score
from ape.walk_forward import (run, synthetic_fixture, config, dataset, walk_forward_folds, issue_forecasts,
                              reconcile_issued, summarize_pairs)
from ape.validation import Sample, rolling_origin_splits

ROOT=pathlib.Path(__file__).resolve().parents[1]


def fixture():
    return synthetic_fixture()


def with_hash(record,key):
    record[key]=fingerprint({k:v for k,v in record.items() if k!=key})
    return record


class PredictionContractTests(unittest.TestCase):
    def test_representation_domains_and_joint_marginal_distinction(self):
        self.assertEqual(distribution({"kind":"binary"},{"kind":"binary","p":.25})["p"],.25)
        shape={"kind":"count","max_count":3}
        self.assertEqual(outcome(shape,3),3)
        for bad in (-1,4,True,1.25):
            with self.assertRaises(ValueError): outcome(shape,bad)
        self.assertEqual(outcome(shape,None),None)
        self.assertEqual(distribution(shape,{"kind":"count","max_count":3,"probabilities":[.1,.2,.3,.4]})["max_count"],3)
        for bad in ([.1,.2,.3], [.1,.2,.3,.5], [.1,.2,.8,-.1], [True,0,0,0]):
            with self.assertRaises(ValueError):
                distribution(shape,{"kind":"count","max_count":3,"probabilities":bad})
        ms={"kind":"multiclass","classes":["a","b","c"]}
        with self.assertRaises(ValueError): distribution(ms,{"kind":"multiclass","classes":["b","a","c"],"probabilities":[.2,.3,.5]})
        with self.assertRaises(ValueError): spec({"kind":"multiclass","classes":["a","a"]})
        with self.assertRaises(ValueError): outcome(ms,"other")
        j={"kind":"joint_empirical","components":["x","y"]}
        m={"kind":"marginal_quantiles","components":["x","y"],"levels":[.1,.9]}
        self.assertAlmostEqual(score(j,{"kind":"joint_empirical","components":["x","y"],"draws":[[0.,0.]]},[3.,4.]),5)
        self.assertAlmostEqual(score(m,{"kind":"marginal_quantiles","components":["x","y"],"levels":[.1,.9],"values":[[0,2],[0,2]]},[1,1]),.1)
        with self.assertRaises(ValueError): distribution(j,{"kind":"marginal_quantiles","components":["x","y"],"levels":[.1,.9],"values":[[0,1],[0,1]]})
        with self.assertRaises(ValueError): distribution(j,{"kind":"joint_empirical","components":["x","y"],"draws":[[0]]})
        with self.assertRaises(ValueError): distribution(j,{"kind":"joint_empirical","components":["y","x"],"draws":[[0,1]]})

    def test_quantile_shape_value_time_and_support_rejection(self):
        shape={"kind":"quantile","levels":[.1,.5,.9]}
        for bad in ([1,0,2], [1,2], [0,float("inf"),3],[True,1,2]):
            with self.assertRaises(ValueError): distribution(shape,{"kind":"quantile","levels":[.1,.5,.9],"values":bad})
        for bad in ([.2,.2],[0,.9],[.9,.1]):
            with self.assertRaises(ValueError): spec({"kind":"quantile","levels":bad})
        t=fixture()["targets"][0]
        for k,v in (("target_start",t["origin"]),("horizon_seconds",1),("target_end",t["origin"]),("origin","2024-01-01")):
            bad={**t,k:v}
            with self.assertRaises(ValueError):target(bad)
        with self.assertRaises(ValueError): distribution({"kind":"binary"},{"kind":"binary","p":True})

    def test_seal_verify_and_rehash_negative(self):
        p=run(fixture())["issuances"][0]["forecasts"][0]["prediction"]
        self.assertEqual(verify_prediction(p),p)
        for key,value in (("available_at","2099-01-01T00:00:00Z"),("formal_gate_advanced",True),("evidence_lane","PROSPECTIVE"),("state","ABSTAIN"),("model_id","not-actual")):
            a=copy.deepcopy(p);a[key]=value;with_hash(a,"prediction_sha256")
            with self.assertRaises(ValueError):verify_prediction(a)
        altered={**p,"uncertainty":"forged no digest"}
        with self.assertRaises(ValueError): verify_prediction(altered)

    def test_outcome_pmf_zero_and_unknown_scores_not_fabricated(self):
        shape={"kind":"count","max_count":2}
        p={"kind":"count","max_count":2,"probabilities":[.5,.5,0.]}
        with self.assertRaises(ValueError):score(shape,p,2)
        with self.assertRaises(ValueError):score(shape,p,None)


class WalkForwardTests(unittest.TestCase):
    def test_registry_evidence_status_and_command(self):
        reg=registry()
        status={r["id"]:r for r in reg["entries"]}
        self.assertEqual(sum(r["status"]=="RUNNABLE_V2" for r in status.values()),4)
        self.assertEqual(sum(r["status"]=="SOURCE_VERIFIED_P91" for r in status.values()),17)
        self.assertEqual(status["pysr"]["status"],"DOCUMENTED_NOT_INTEGRATED")
        self.assertIsNone(status["pysr"]["reproduce"])
        self.assertEqual(status["Q_POOL_EQUAL"]["kind"],"PRIMITIVE")
        self.assertEqual(status["historical_binary_v1"]["status"],"RUNNABLE_EXISTING")

    def test_all_representations_actual_models_counts_and_coverage(self):
        r=run(fixture())
        self.assertEqual(r,run(fixture()))
        self.assertEqual(r["issued_target_count"],56)
        self.assertEqual(len(r["paired_rows"]),168)
        self.assertEqual(len(r["comparison_groups"]),8)
        self.assertEqual({g["representation"] for g in r["comparison_groups"]},
                         {"binary","multiclass","count","quantile","joint_empirical","marginal_quantiles"})
        self.assertEqual({g["horizon_seconds"] for g in r["comparison_groups"] if g["series_id"]=="binary"},{86400,172800})
        for g in r["comparison_groups"]:
            self.assertEqual(len({x["common_count"] for x in g["candidates"]}),1)
            self.assertEqual(len(g["common_target_ids"]),g["candidates"][0]["common_count"])
            self.assertEqual(g["ranking"].split(";")[0],"NO_AUTOMATIC_SELECTION")
        missing=[x for x in r["paired_rows"] if x["target_id"]=="count-1-12"]
        self.assertEqual(len(missing),3)
        self.assertTrue(all(x["outcome_status"]=="UNKNOWN" and not x["paired"] and x["candidate_loss"] is None for x in missing))
        fail=[x for x in r["paired_rows"] if x["series_id"]=="binary_constant" and x["candidate_id"]=="binary_logistic_trend"]
        self.assertTrue(fail and all(x["candidate_state"]=="BASELINE" and x["candidate_reason"]=="NATIVE_LOGISTIC_FIT_OR_PREDICT_FAILED" for x in fail))
        self.assertTrue(all(x["candidate_loss"]==x["baseline_loss"] for x in fail))
        good=[i for i in r["issuances"] if i["source"]["target"]["series_id"]=="binary"]
        self.assertTrue(any(w["prediction"]["model_id"]=="binary_logistic_trend" for i in good for w in i["forecasts"]))

    def test_raw_origin_windows_and_native_split_parity_on_known_rows(self):
        x=fixture();c=config(x["config"]);ts,revs=dataset(x["targets"],x["observations"])
        f=list(walk_forward_folds(ts,c))
        self.assertEqual(len(f),7)
        self.assertEqual(len({t["origin"] for t in f[0]["train"]}),5)
        self.assertEqual(len({t["origin"] for t in f[-1]["train"]}),11)
        sliding=list(walk_forward_folds(ts,{**c,"expanding":False}))
        self.assertEqual(len({t["origin"] for t in sliding[-1]["train"]}),5)
        self.assertEqual([v["origin"] for v in f],[v["origin"] for v in sliding])
        subset=[t for t in ts if t["series_id"]=="binary" and t["horizon_seconds"]==86400]
        samples=[Sample(t["target_id"],t["series_id"],t["origin"],t["target_end"],
                        next(r["available_at"] for r in revs[t["target_id"]] if r["revision_id"]=="r1")) for t in subset]
        native=list(rolling_origin_splits(samples,train_origins=5,calibration_origins=3,test_origins=1,expanding=True))
        r=run(x)
        v2=[i for i in r["issuances"] if i["source"]["target"]["series_id"]=="binary" and i["source"]["target"]["horizon_seconds"]==86400]
        self.assertEqual(len(native),len(v2))
        for old,new in zip(native,v2):
            self.assertEqual([v.sample_id for v in old.split.train],[v["target"]["target_id"] for v in new["source"]["train"]])
            self.assertEqual([v.sample_id for v in old.split.calibration],[v["target"]["target_id"] for v in new["source"]["development"]])
        self.assertTrue(any(x["reason"]=="TARGET_OVERLAP_PURGED" for i in r["issuances"] for x in i["source"]["excluded"]))
        self.assertTrue(any(x["reason"]=="LABEL_UNKNOWN_OR_NOT_RELEASED" for i in r["issuances"] for x in i["source"]["excluded"]))

    def test_future_outcomes_and_late_revisions_invariant_at_each_origin(self):
        original=fixture()
        expected=run(original)
        origins=sorted({i["source"]["target"]["origin"] for i in expected["issuances"]})
        shape={t["target_id"]:t["spec"] for t in original["targets"]}
        for edge in origins:
            modified=copy.deepcopy(original)
            for obs in modified["observations"]:
                if obs["available_at"] >= edge:
                    s=shape[obs["target_id"]];y=obs["label"];k=s["kind"]
                    obs["label"]=(1-y if k=="binary" else s["classes"][(s["classes"].index(y)+1)%len(s["classes"])] if k=="multiclass" else (y+1)%(s["max_count"]+1) if k=="count" else y+101 if k=="quantile" else [v+97 for v in y])
            # Add revised labels on an early training origin, but only after
            # the currently tested issuance; no early source/model changes.
            modified["observations"].append({"target_id":"binary-1-00","revision_id":"future-stress",
                                             "available_at":"2025-01-01T00:00:00Z","label":1})
            altered=run(modified)
            before=[i for i in expected["issuances"] if i["source"]["target"]["origin"]<=edge]
            after=[i for i in altered["issuances"] if i["source"]["target"]["origin"]<=edge]
            self.assertEqual(before,after)
        for i in expected["issuances"]:
            source=i["source"]
            for part,cut in (("train",source["raw_boundary"]["development_start"]),("development",source["raw_boundary"]["origin"])):
                self.assertTrue(all(r["available_at"]<cut and r["target"]["target_end"]<cut for r in source[part]))

    def test_budget_fallback_and_abstain_no_information(self):
        x=fixture();x["config"]["max_fit_attempts"]=1
        r=run(x)
        selected=[w for i in r["issuances"] for w in i["forecasts"] if w["prediction"]["candidate_id"]=="development_recent"]
        self.assertTrue(all(w["prediction"]["state"]=="BASELINE" and w["failure_reason"]=="PREDECLARED_FIT_BUDGET_EXHAUSTED" for w in selected))
        self.assertTrue(all(w["attempted_fit_count"]==0 for w in selected))
        x=fixture();x["observations"]=[]
        r=run(x)
        self.assertTrue(all(w["prediction"]["state"]=="ABSTAIN" and w["prediction"]["distribution"] is None for i in r["issuances"] for w in i["forecasts"]))
        self.assertTrue(all(not p["paired"] and p["outcome_status"]=="UNKNOWN" for p in r["paired_rows"]))

    def test_duplicate_reconciliation_and_rehashed_leakage_fails(self):
        x=fixture();r=run(x);ts,revs=dataset(x["targets"],x["observations"])
        issued=r["issuances"];cut=x["reconciled_at"]
        self.assertEqual(reconcile_issued(issued+issued,revs,reconciled_at=cut),r["paired_rows"])
        bad=copy.deepcopy(issued[0]);source=bad["source"]
        source["train"][0]["available_at"]="2099-01-01T00:00:00.000000Z"
        bad["source_sha256"]=fingerprint(source)
        for w in bad["forecasts"]:
            w["prediction"]["source_sha256"]=bad["source_sha256"]
            with_hash(w["prediction"],"prediction_sha256")
        with_hash(bad,"issuance_sha256")
        with self.assertRaisesRegex(ValueError,"fitting evidence"):
            reconcile_issued([bad],revs,reconciled_at=cut)
        bad=copy.deepcopy(issued[0])
        bad["forecasts"][0]["actual_model"]["train_ids"].append("unadmitted")
        bad["forecasts"][0]["prediction"]["model_sha256"]=fingerprint(bad["forecasts"][0]["actual_model"])
        with_hash(bad["forecasts"][0]["prediction"],"prediction_sha256")
        with_hash(bad,"issuance_sha256")
        with self.assertRaisesRegex(ValueError,"unadmitted"):
            reconcile_issued([bad],revs,reconciled_at=cut)
        # Distinct valid issuance for the same target cannot be counted twice.
        alt=copy.deepcopy(issued[0]);alt["source"]["provenance"]["license"]="other"
        alt["source_sha256"]=fingerprint(alt["source"])
        for w in alt["forecasts"]:
            w["prediction"]["source_sha256"]=alt["source_sha256"];with_hash(w["prediction"],"prediction_sha256")
        with_hash(alt,"issuance_sha256")
        with self.assertRaisesRegex(ValueError,"conflicting issue"):
            reconcile_issued([issued[0],alt],revs,reconciled_at=cut)

    def test_rehashed_logical_alias_and_fitted_revision_catalog(self):
        x=fixture();r=run(x);_,revs=dataset(x["targets"],x["observations"])
        original=r["issuances"][0];cut=x["reconciled_at"]
        def rehash(a):
            a["source_sha256"]=fingerprint(a["source"])
            for w in a["forecasts"]:
                p=w["prediction"];m=w["actual_model"]
                p["target"]=a["source"]["target"]
                if p["state"]!="ABSTAIN":
                    for part,key in (("train","training_sha256"),("development","development_sha256")):
                        m[key]=fingerprint([z for z in a["source"][part] if z["target"]["target_id"] in m[part+"_ids"]])
                    p["model_sha256"]=fingerprint(m)
                p["source_sha256"]=a["source_sha256"]
                with_hash(p,"prediction_sha256")
            return with_hash(a,"issuance_sha256")
        alias=copy.deepcopy(original)
        old=alias["source"]["target"]["target_id"]
        alias["source"]["target"]["target_id"]=old+"-alias"
        revs[old+"-alias"]=[{**v,"target_id":old+"-alias"} for v in revs[old]]
        rehash(alias)
        for check_catalog in (True,False):
            with self.assertRaisesRegex(ValueError,"logical identity"):
                reconcile_issued([original,alias],revs,reconciled_at=cut,verify_fit_catalog=check_catalog)
        duplicate=copy.deepcopy(original)
        row=copy.deepcopy(duplicate["source"]["train"][0])
        tid=row["target"]["target_id"]
        row["target"]["target_id"]=tid+"-fit-alias"
        revs[tid+"-fit-alias"]=[{**v,"target_id":tid+"-fit-alias"} for v in revs[tid]]
        duplicate["source"]["train"].insert(1,row)
        rehash(duplicate)
        with self.assertRaisesRegex(ValueError,"fitting evidence"):
            reconcile_issued([duplicate],revs,reconciled_at=cut)
        for part in ("train","development"):
            source=next(i for i in r["issuances"] if i["source"]["target"]["series_id"]=="binary" and i["source"][part])
            forged=copy.deepcopy(source)
            forged["source"][part][0]["label"]=1-forged["source"][part][0]["label"]
            rehash(forged)
            with self.assertRaisesRegex(ValueError,"revision catalog"):
                reconcile_issued([forged],revs,reconciled_at=cut)
            # Detached checks are deliberately structural, not truth or fit replay.
            self.assertEqual(len(reconcile_issued([forged],revs,reconciled_at=cut,verify_fit_catalog=False)),3)

    def test_catalog_latest_fit_revision_and_delayed_cutoff(self):
        x=fixture();r=run(x);_,revs=dataset(x["targets"],x["observations"])
        a=next(i for i in r["issuances"] if i["source"]["target"]["series_id"]=="binary" and i["source"]["train"])
        row=a["source"]["train"][0];tid=row["target"]["target_id"]
        edge=a["source"]["raw_boundary"]["development_start"]
        base=reconcile_issued([a],revs,reconciled_at=x["reconciled_at"])
        amended=copy.deepcopy(revs)
        amended[tid].append({"target_id":tid,"revision_id":"at-train-boundary","available_at":edge,"label":1-row["label"]})
        self.assertEqual(reconcile_issued([a],amended,reconciled_at=x["reconciled_at"]),base)
        # A known newer revision released before the actual boundary invalidates
        # the committed old revision even when its value happens to agree.
        amended[tid][-1]["available_at"]="2024-01-05T23:59:59Z"
        amended[tid][-1]["label"]=row["label"]
        with self.assertRaisesRegex(ValueError,"revision catalog"):
            reconcile_issued([a],amended,reconciled_at=x["reconciled_at"])
        amended[tid][-1]["label"]=None
        with self.assertRaisesRegex(ValueError,"revision catalog"):
            reconcile_issued([a],amended,reconciled_at=x["reconciled_at"])

    def test_mutated_candidate_roster_cannot_hide_issued_cases(self):
        from tools.run_prediction_v2 import verify_report
        x=fixture();r=run(x);_,revs=dataset(x["targets"],x["observations"])
        roster=x["config"]["candidates"]
        self.assertEqual(verify_report(r),r["run_sha256"])
        self.assertEqual(len(reconcile_issued(r["issuances"],revs,reconciled_at=x["reconciled_at"],
                                             declared_candidates=roster)),56*len(roster))
        for drop_all in (True,False):
            forged=copy.deepcopy(r)
            issue=forged["issuances"][0];tid=issue["source"]["target"]["target_id"]
            dropped={w["prediction"]["candidate_id"] for w in issue["forecasts"][1:]} if drop_all else {roster[0]}
            issue["forecasts"]=[w for w in issue["forecasts"] if w["prediction"]["candidate_id"] not in dropped]
            with_hash(issue,"issuance_sha256")
            forged["paired_rows"]=[row for row in forged["paired_rows"] if row["target_id"]!=tid or row["candidate_id"] not in dropped]
            if drop_all:
                forged["comparison_groups"]=summarize_pairs(forged["paired_rows"],roster)
            with_hash(forged,"run_sha256")
            self.assertEqual(forged["issued_target_count"],56)
            with self.assertRaisesRegex(ValueError,"declared candidate roster"):
                verify_report(forged)
            with self.assertRaisesRegex(ValueError,"declared candidate roster"):
                reconcile_issued([issue],revs,reconciled_at=x["reconciled_at"],declared_candidates=roster)
        missing=copy.deepcopy(r);missing["paired_rows"].pop(0);with_hash(missing,"run_sha256")
        with self.assertRaises(ValueError):
            verify_report(missing)

    def test_different_coverage_not_used_for_common_candidate_comparison(self):
        report=run(fixture())
        rows=[copy.deepcopy(x) for x in report["paired_rows"] if x["series_id"]=="binary_constant"]
        chosen=next(x for x in rows if x["candidate_id"]=="recent" and x["paired"])
        chosen["paired"]=False
        chosen["candidate_state"]="ABSTAIN"
        chosen["candidate_loss"]=chosen["baseline_loss"]=None
        table=summarize_pairs(rows,fixture()["config"]["candidates"])[0]
        entries={x["candidate_id"]:x for x in table["candidates"]}
        self.assertEqual(entries["recent"]["paired_count"]+1,entries["development_recent"]["paired_count"])
        self.assertEqual(entries["recent"]["common_count"],entries["development_recent"]["common_count"])
        self.assertNotIn(chosen["target_id"],table["common_target_ids"])
        bad=copy.deepcopy(rows)
        bad[0]["outcome"]=1-bad[0]["outcome"]
        with self.assertRaisesRegex(ValueError,"identical observed case"):
            summarize_pairs(bad,fixture()["config"]["candidates"])

    def test_invalid_observation_and_duplicate_target_refused(self):
        x=fixture()
        for fn in (lambda y:y["observations"].append(copy.deepcopy(y["observations"][0])),
                   lambda y:y["targets"].append(copy.deepcopy(y["targets"][0])),
                   lambda y:y["observations"][0].update(available_at="2020-01-01T00:00:00Z"),
                   lambda y:y["observations"][0].update(available_at=None),
                   lambda y:y["observations"].append({**y["observations"][0],"revision_id":"ambiguous"})):
            a=copy.deepcopy(x);fn(a)
            with self.assertRaises(ValueError):run(a)

    def test_latest_visible_null_revision_and_future_score_unchanged(self):
        x=fixture();r=run(x)
        tid="binary-1-08"
        x["observations"].append({"target_id":tid,"revision_id":"null-late","available_at":"2024-01-16T00:00:00Z","label":None})
        new=run(x)
        before=[i for i in r["issuances"] if i["source"]["target"]["origin"]<"2024-01-16"]
        after=[i for i in new["issuances"] if i["source"]["target"]["origin"]<"2024-01-16"]
        self.assertEqual(before,after)
        self.assertTrue(all(p["outcome_status"]=="UNKNOWN" and not p["paired"] for p in new["paired_rows"] if p["target_id"]==tid))

    def test_real_cli_repeat_immutable_catalog_and_legacy_entrypoint(self):
        cli=ROOT/"tools"/"run_prediction_v2.py"
        def invoke(*args):
            return subprocess.run([sys.executable,str(cli),*map(str,args)],cwd=ROOT,capture_output=True,text=True,check=True)
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);p=d/"demo.json";q=d/"catalog.json";source=d/"input.json";other=d/"run.json"
            source.write_text(canonical_json(fixture()),encoding="utf-8")
            first=invoke("demo",p);raw=p.read_bytes()
            self.assertEqual(invoke("demo",p).stdout,first.stdout)
            self.assertEqual(p.read_bytes(),raw)
            self.assertEqual(invoke("run",source,other).stdout,first.stdout)
            self.assertEqual(other.read_bytes(),raw)
            self.assertEqual(invoke("verify",p).stdout.strip(),json.loads(raw)["run_sha256"])
            forged=json.loads(raw);forged["paired_rows"][0]["candidate_loss"]=99
            with_hash(forged,"run_sha256")
            other.write_text(canonical_json(forged),encoding="utf-8")
            rejected=subprocess.run([sys.executable,str(cli),"verify",str(other)],cwd=ROOT,capture_output=True)
            self.assertNotEqual(rejected.returncode,0)
            invoke("catalog",q)
            self.assertEqual(json.loads(q.read_bytes()),registry())
            failed=subprocess.run([sys.executable,str(cli),"demo",str(q)],cwd=ROOT,capture_output=True)
            self.assertNotEqual(failed.returncode,0)
            self.assertEqual(json.loads(q.read_bytes()),registry())
            legacy=subprocess.run([sys.executable,str(ROOT/"tools"/"run_historical.py"),"--help"],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(legacy.returncode,0)
            self.assertIn("reconcile",legacy.stdout)


if __name__=="__main__":
    unittest.main()
