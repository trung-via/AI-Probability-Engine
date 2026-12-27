import copy
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from collections import Counter
from ape.algorithm_candidates_v3 import (beta_binomial,dirichlet_multinomial,_count_probs,
                                           options,fit_v3,V3_CANDIDATES,CANDIDATES,
                                           _scale_positive_mass,_equal_mixture)
from ape.algorithm_walk_v3 import run,demo_fixture
from ape.algorithm_registry_v3 import inventory,dependencies,backlog
from ape.forecast_contract import distribution,verify_prediction
from ape.model_registry import BASELINE, CandidateUnavailable
from ape.core import fingerprint

ROOT=pathlib.Path(__file__).resolve().parents[1]


class NativeAlgorithmTests(unittest.TestCase):
    def test_analytic_beta_binomial_dirichlet_and_conditional_count(self):
        self.assertEqual(beta_binomial(0,2,3),[1.])
        self.assertTrue(all(math.isclose(v,.25) for v in beta_binomial(3,1,1)))
        for k,p in enumerate(beta_binomial(2,2,1)):
            self.assertAlmostEqual(p,[1/6,1/3,1/2][k])
        self.assertAlmostEqual(sum(beta_binomial(4096,.1,3)),1.)
        for v in (0,-1,float("nan")):
            with self.assertRaises(ValueError):beta_binomial(3,v,1)
        rule={"trials":2,"components":["a","b"],"classes":{"a":[0,2],"b":[1,1],"c":[2,0]}}
        self.assertTrue(all(math.isclose(v,1/3) for v in dirichlet_multinomial(rule,["c","a","b"],[1,1])))
        self.assertEqual(_count_probs(4,0),[1.,0.,0.,0.,0.])
        p=_count_probs(2,2.)
        self.assertAlmostEqual(p[0],1/5)
        self.assertAlmostEqual(p[1],2/5)
        self.assertAlmostEqual(p[2],2/5)
        q=_count_probs(2,2.,1.)
        self.assertAlmostEqual(q[0],9/19)
        self.assertAlmostEqual(q[1],6/19)
        self.assertAlmostEqual(q[2],4/19)
        positive=_count_probs(2,2.,positive=True)
        self.assertEqual(positive[0],0.)
        self.assertAlmostEqual(positive[1],.5)

    def test_extreme_valid_parameters_fallback_without_aborting_other_arms(self):
        x=demo_fixture();x["algorithm_options"]["beta_concentration"]=5e-324
        x["algorithm_options"]["decay"]=5e-324
        r=run(x)
        self.assertEqual(r["issued_target_count"],77)
        self.assertEqual(len(r["paired_rows"]),77*len(CANDIDATES))
        betas=[p for p in r["paired_rows"] if p["candidate_id"]=="beta_binomial" and p["series_id"]=="trial"]
        self.assertEqual(len(betas),7)
        self.assertTrue(all(p["candidate_state"]=="BASELINE" and p["candidate_reason"]=="BETA_CONCENTRATION_UNREPRESENTABLE" for p in betas))
        self.assertTrue(all(p["candidate_state"]=="PREDICT" for p in r["paired_rows"] if p["candidate_id"]=="recent"))
        self.assertTrue(any(p["candidate_reason"]=="ALL_HISTORY_WEIGHTS_UNDERFLOW" for p in r["paired_rows"]))
        for i in r["issuances"]:
            for w in i["forecasts"]:
                if w["failure_reason"] in ("ALL_HISTORY_WEIGHTS_UNDERFLOW","BETA_CONCENTRATION_UNREPRESENTABLE"):
                    self.assertEqual(w["attempted_fit_count"],1)
                    self.assertEqual(w["actual_model"],i["forecasts"][0]["actual_model"])
        # Small normal parameters are legitimate. Parenthesized remainder in
        # the recurrence avoids cancellation of tiny b at the final step.
        p=beta_binomial(4096,1e-20,2e-20)
        self.assertTrue(all(v>0 for v in p))
        self.assertAlmostEqual(sum(p),1.)
        with self.assertRaisesRegex(CandidateUnavailable,"POSITIVE_MASS_UNDERFLOW"):
            _count_probs(4096,.1)

    def test_extreme_finite_quantile_labels_preserve_roster(self):
        x=demo_fixture()
        for o in x["observations"]:
            if o["target_id"].startswith("quantile"):
                o["label"]=1.7e308 if int(o["target_id"].split("-")[-1])%2 else -1.7e308
        r=run(x)
        self.assertEqual(len(r["paired_rows"]),77*len(CANDIDATES))
        gaussian=[p for p in r["paired_rows"] if p["candidate_id"]=="gaussian_quantiles" and p["series_id"]=="quantile"]
        self.assertEqual(len(gaussian),7)
        self.assertTrue(all(p["candidate_state"]=="BASELINE" and p["candidate_reason"] in
                           ("GAUSSIAN_SCALE_UNREPRESENTABLE","NONFINITE_PREDICTIVE_QUANTILE") for p in gaussian))
        self.assertTrue(all(p["candidate_state"]=="PREDICT" for p in r["paired_rows"] if p["candidate_id"]=="recent"))

    def test_hurdle_scaling_underflow_keeps_all_held_cases_paired(self):
        # Exact W12 counterexample: finite conditional last mass, but after
        # hurdle multiplication it would become literal zero in binary64.
        x=demo_fixture();x["targets"]=[];x["observations"]=[]
        x["config"].update(train_origins=14,development_origins=3,candidates=["hurdle_poisson_bounded","recent"])
        x["reconciled_at"]="2024-02-01T00:00:00Z"
        d=datetime(2024,1,1,tzinfo=timezone.utc)
        fmt=lambda t:t.strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(20):
            o=d+timedelta(days=i);e=o+timedelta(days=1);tid=f"count-{i}"
            x["targets"].append({"target_id":tid,"series_id":"count","target_definition":"Synthetic deterministic count outcome",
                "origin":fmt(o),"target_start":fmt(o+timedelta(hours=1)),"target_end":fmt(e),
                "horizon_seconds":86400,"spec":{"kind":"count","max_count":177}})
            x["observations"].append({"target_id":tid,"revision_id":"r1","available_at":fmt(e+timedelta(hours=1)),
                                      "label":1 if i==0 else 177 if i>=17 else 0})
        tail=_count_probs(177,1.,positive=True)[-1]
        self.assertGreater(tail,0)
        self.assertEqual(tail*(2/15),0.)
        r=run(x)
        self.assertEqual(r["issued_target_count"],3)
        self.assertEqual(len(r["paired_rows"]),6)
        self.assertTrue(all(p["paired"] and p["loss_error"] is None for p in r["paired_rows"]))
        for i in r["issuances"]:
            w=next(w for w in i["forecasts"] if w["prediction"]["candidate_id"]=="hurdle_poisson_bounded")
            self.assertEqual(w["prediction"]["state"],"BASELINE")
            self.assertEqual(w["failure_reason"],"POSITIVE_MASS_UNDERFLOW")
            self.assertEqual(w["attempted_fit_count"],1)
            self.assertEqual(w["actual_model"],i["forecasts"][0]["actual_model"])
            self.assertGreater(w["prediction"]["distribution"]["probabilities"][-1],0)
        self.assertEqual(_scale_positive_mass([0,1],.25),[0,.25])
        self.assertEqual(_equal_mixture([0,5e-324],[0,5e-324]),[0,5e-324])
        with self.assertRaisesRegex(CandidateUnavailable,"POSITIVE_MASS_UNDERFLOW"):
            _equal_mixture([5e-324],[0])

    def test_direct_composition_rejects_truncated_alpha_or_support(self):
        rule={"trials":2,"components":["a","b"],"classes":{"a":[0,2],"b":[1,1],"c":[2,0]}}
        for alpha in ([1],[1,1,1],[0,1],[float("inf"),1]):
            with self.assertRaises(ValueError):dirichlet_multinomial(rule,["a","b","c"],alpha)
        for order in (["a","b"],["a","b","b"],["a","b","unknown"]):
            with self.assertRaises(ValueError):dirichlet_multinomial(rule,order,[1,1])
        with self.assertRaises(ValueError):dirichlet_multinomial({**rule,"classes":{"a":[0],"b":[1,1],"c":[2,0]}},["a","b","c"],[1,1])

    def test_complete_composition_support_and_domain_rejects(self):
        x=demo_fixture();base=x["algorithm_options"]
        for edit in (
            lambda a:a["composition_rules"]["Synthetic composition"]["classes"].pop("0,3"),
            lambda a:a["composition_rules"]["Synthetic composition"]["classes"].update({"0,3":[1,2]}),
            lambda a:a["composition_rules"]["Synthetic composition"]["classes"].update({"0,3":[0,2]}),
            lambda a:a["bounded_count_definitions"].append("Synthetic trial"),
            lambda a:a.update(decay=1),
            lambda a:a.update(period_seconds=True),
        ):
            bad=copy.deepcopy(base);edit(bad)
            with self.assertRaises(ValueError):options(bad)
        bad=copy.deepcopy(x)
        next(r for r in bad["observations"] if r["target_id"].startswith("trial-"))["label"]=5
        with self.assertRaises(ValueError):run(bad)
        bad=copy.deepcopy(x)
        bad["algorithm_options"]["composition_rules"]["Synthetic composition"]["classes"]["wrong"]=bad["algorithm_options"]["composition_rules"]["Synthetic composition"]["classes"].pop("0,3")
        with self.assertRaisesRegex(ValueError,"composition declaration"):run(bad)

    def test_every_registered_arm_runs_and_actual_fallback_is_bound(self):
        r=run(demo_fixture())
        self.assertEqual(r,run(demo_fixture()))
        self.assertEqual(r["issued_target_count"],77)
        self.assertEqual(len(r["paired_rows"]),77*len(CANDIDATES))
        self.assertEqual(len(r["comparison_groups"]),11)
        success=Counter()
        for issue in r["issuances"]:
            predictions=[verify_prediction(w["prediction"]) for w in issue["forecasts"]]
            self.assertEqual({p["candidate_id"] for p in predictions},{BASELINE,*CANDIDATES})
            self.assertEqual(len(predictions),1+len(CANDIDATES))
            for w,p in zip(issue["forecasts"],predictions):
                self.assertEqual(p["model_sha256"],fingerprint(w["actual_model"]))
                self.assertEqual(p["source_sha256"],fingerprint(issue["source"]))
                if p["state"]=="PREDICT":
                    success[p["candidate_id"]]+=1
                    distribution(p["target"]["spec"],p["distribution"])
                elif p["state"]=="BASELINE":
                    self.assertEqual(p["distribution"],predictions[0]["distribution"])
                    self.assertEqual(w["actual_model"],issue["forecasts"][0]["actual_model"])
                else:self.assertIsNone(p["distribution"])
        self.assertEqual(set(success),{BASELINE,*CANDIDATES})
        self.assertTrue(any(p["outcome_status"]=="UNKNOWN" and not p["paired"] for p in r["paired_rows"]))
        for group in r["comparison_groups"]:
            self.assertEqual(len({a["common_count"] for a in group["candidates"]}),1)
            self.assertTrue(group["ranking"].startswith("NO_AUTOMATIC_SELECTION"))
        for name,series in (("beta_binomial","trial"),("dirichlet_multinomial","composition"),("nb_bounded","overdispersed")):
            actual=[p for p in r["paired_rows"] if p["candidate_id"]==name and p["series_id"]==series and p["candidate_state"]=="PREDICT"]
            self.assertTrue(actual)

    def test_fitted_source_future_and_held_perturbation_invariance(self):
        x=demo_fixture();r=run(x)
        origins=sorted({i["source"]["target"]["origin"] for i in r["issuances"]})
        shapes={t["target_id"]:t["spec"] for t in x["targets"]}
        for edge in origins:
            changed=copy.deepcopy(x)
            for obs in changed["observations"]:
                if obs["available_at"]<edge:continue
                s=shapes[obs["target_id"]];y=obs["label"];k=s["kind"]
                obs["label"]=(1-y if k=="binary" else
                  s["classes"][(s["classes"].index(y)+1)%len(s["classes"])] if k=="multiclass" else
                  (y+1)%(s["max_count"]+1) if k=="count" else y+10 if k=="quantile" else [v+17 for v in y])
            changed["observations"].append({"target_id":"binary-1-00","revision_id":"late_test",
                                             "available_at":"2025-01-01T00:00:00Z","label":1})
            q=run(changed)
            self.assertEqual([i for i in r["issuances"] if i["source"]["target"]["origin"]<=edge],
                             [i for i in q["issuances"] if i["source"]["target"]["origin"]<=edge])
        i=next(i for i in r["issuances"] if i["source"]["target"]["series_id"]=="trial")
        sour=copy.deepcopy(i["source"]);sour["train"][0]["available_at"]="2099-01-01T00:00:00.000000Z"
        with self.assertRaisesRegex(ValueError,"fitting evidence"):
            fit_v3("beta_binomial",sour,x["algorithm_options"],x["config"])

    def test_missing_no_information_and_non_admitted_count(self):
        x=demo_fixture();x["observations"]=[]
        r=run(x)
        self.assertTrue(all(w["prediction"]["state"]=="ABSTAIN" for i in r["issuances"] for w in i["forecasts"]))
        self.assertTrue(all(p["outcome_status"]=="UNKNOWN" and not p["paired"] for p in r["paired_rows"]))
        x=demo_fixture();x["algorithm_options"]["period_seconds"]=366*86400
        r=run(x)
        seasonal=[p for p in r["paired_rows"] if p["candidate_id"]=="seasonal_empirical"]
        self.assertTrue(all(p["candidate_reason"]=="NO_ADMITTED_SEASONAL_PHASE_MATCH" for p in seasonal))
        x=demo_fixture()
        for y in x["observations"]:
            if y["target_id"].startswith(("count-","overdispersed-")):y["label"]=0
        r=run(x)
        for p in r["paired_rows"]:
            if p["series_id"] not in ("count","overdispersed"):continue
            if p["candidate_id"] in ("nb_bounded","hurdle_poisson_bounded"):
                self.assertEqual(p["candidate_state"],"BASELINE")
                self.assertTrue(p["candidate_reason"] in ("NO_POSITIVE_NB_OVERDISPERSION","NO_POSITIVE_TRAIN_LABEL"))
            if p["candidate_id"]=="poisson_bounded" and p["paired"]:self.assertEqual(p["candidate_loss"],0.)

        # Fit all-zero history, then a positive held case; exact zero mass
        # has nonfinite NLL, not a clipped finite score or dropped target.
        x["observations"]=[{**o,"label":1} if o["target_id"]=="count-1-08" else o for o in x["observations"]]
        r=run(x)
        p=next(p for p in r["paired_rows"] if p["target_id"]=="count-1-08" and p["candidate_id"]=="poisson_bounded")
        self.assertEqual(p["outcome_status"],"RESOLVED")
        self.assertEqual(p["loss_error"],"NONFINITE_OR_UNAVAILABLE_SCORE")
        self.assertFalse(p["paired"])
        self.assertIsNone(p["candidate_loss"])

    def test_inventories_and_cli_immutable_replay(self):
        rows=inventory()["entries"];status=Counter(r["status"] for r in rows)
        self.assertEqual(status,{"RUNNABLE_V2":4,"RUNNABLE_EXISTING":1,"SOURCE_VERIFIED_P91":17,
                                 "DOCUMENTED_NOT_INTEGRATED":6,"RUNNABLE_V3":10})
        self.assertEqual({r["id"] for r in rows if r["status"]=="RUNNABLE_V3"},set(V3_CANDIDATES))
        self.assertTrue(all(r["adapter_entrypoint"] is None and r["runtime_benchmark"] is None for r in dependencies()["rows"]))
        self.assertTrue(all(r["entrypoint"] is None for r in backlog()["entries"]))
        cli=ROOT/"tools"/"run_algorithm_v3.py"
        def go(*a,check=True):
            return subprocess.run([sys.executable,str(cli),*map(str,a)],cwd=ROOT,capture_output=True,check=check)
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);p=d/"report.json";s=d/"input.json";q=d/"repeat.json"
            go("fixture",s);go("demo",p);go("run",s,q)
            self.assertEqual(p.read_bytes(),q.read_bytes())
            go("demo",p)
            for cmd in ("registry","dependencies","backlog"):
                out=d/(cmd+".json");go(cmd,out)
                self.assertTrue(json.loads(out.read_bytes()))
            self.assertNotEqual(go("registry",p,check=False).returncode,0)
            self.assertEqual(p.read_bytes(),q.read_bytes())


if __name__=="__main__":unittest.main()
