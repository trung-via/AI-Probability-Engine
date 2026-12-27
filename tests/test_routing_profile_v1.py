import unittest
from copy import deepcopy
from datetime import timedelta
from ape.core import timestamp, fingerprint, canonical_json
from hashlib import sha256
from ape.algorithm_walk_v3 import demo_fixture
from ape.routing_profile_v1 import route, route_all, evaluate_routing, compare_routing
from ape.algorithm_walk_v3 import run
from test_source_registry_v1 import source

def fixture(series=("binary",)):
    p=demo_fixture()
    p["targets"]=[t for t in p["targets"] if t["series_id"] in series]
    names={t["target_id"] for t in p["targets"]}
    p["observations"]=[r for r in p["observations"] if r["target_id"] in names]
    p["provenance"]["source_url"]=source()["source_url"]
    p["config"]["train_origins"]=8
    p["config"]["development_origins"]=2
    return p

class RoutingTests(unittest.TestCase):
    def test_future_labels_and_snapshot_hash_do_not_enter_old_decision(self):
        p=fixture();tid="binary-1-12";a=route(p,tid,source())
        altered=deepcopy(p)
        for r in altered["observations"]:
            if r["target_id"]==tid or r["revision_id"]=="late":
                r["label"]=object()   # deliberate unreadable future labels
        self.assertEqual(a,route(altered,tid,source(b"changed later snapshot")))
        self.assertEqual(a["train_cutoff"],"2024-01-11T00:00:00.000000Z")
        self.assertFalse(a["independent_preoutcome_timestamp"])
        self.assertIsNone(a["fit_success"]);self.assertIsNone(a["expected_loss"])
        self.assertEqual(a["decision_sha256"],fingerprint({k:v for k,v in a.items() if k!="decision_sha256"}))
        earlier=deepcopy(p)
        r=next(r for r in earlier["observations"] if r["target_id"]=="binary-1-01")
        r["label"]=1-r["label"]
        self.assertNotEqual(route(earlier,tid,source())["decision_sha256"],a["decision_sha256"])

    def test_strict_boundary_unknown_distinct_from_zero(self):
        p=fixture();tid="binary-1-12"
        before=route(p,tid,source())
        q=deepcopy(p)
        r=next(r for r in q["observations"] if r["target_id"]=="binary-1-01")
        r["available_at"]=before["train_cutoff"]
        edge=route(q,tid,source())
        self.assertEqual(edge["profile"]["admitted_train"],before["profile"]["admitted_train"]-1)
        self.assertEqual(edge["profile"]["missing_or_delayed_count"],before["profile"]["missing_or_delayed_count"]+1)
        z=deepcopy(p);r=next(r for r in z["observations"] if r["target_id"]=="binary-1-01");r["label"]=None
        missing=route(z,tid,source())
        self.assertEqual(missing["profile"]["admitted_train"],edge["profile"]["admitted_train"])
        z=deepcopy(p);r=next(r for r in z["observations"] if r["target_id"]=="binary-1-01");r["label"]=0
        zero=route(z,tid,source())
        self.assertEqual(zero["profile"]["admitted_train"],before["profile"]["admitted_train"])
        self.assertNotEqual(zero["train_sha256"],missing["train_sha256"])
        self.assertIsNone(route({**p,"observations":[]},tid,source())["selected_candidate"])

    def test_compatible_shape_domain_and_no_development_selection(self):
        p=fixture(("binary","count","trial","composition","joint","quantile"))
        routes=route_all(p,source());self.assertTrue(routes)
        for d in routes:
            status={x["candidate_id"]:x["status"] for x in d["compatibility"]}
            self.assertNotEqual(status["development_recent"],"COMPATIBLE_PRE_FIT_NOT_FIT_SUCCESS")
            if d["target"]["spec"]["kind"]=="binary":
                self.assertEqual(status["beta_binomial"],"UNSUPPORTED_TARGET_KIND")
            if d["target"]["series_id"]=="count":
                self.assertEqual(status["beta_binomial"],"REQUIRES_DECLARED_FIXED_TRIAL_COUNT")
            if d["target"]["series_id"]=="trial":
                self.assertEqual(status["poisson_bounded"],"REQUIRES_DECLARED_BOUNDED_COUNT")
        bad=deepcopy(p);bad["algorithm_options"]["fixed_trial_definitions"].append("Synthetic deterministic binary outcome")
        with self.assertRaises(ValueError):route_all(bad,source())

    def test_source_semantic_identity_and_missing_provenance(self):
        p=fixture();a=source();tid="binary-1-12";r=route(p,tid,a)
        b=source(semantics={**a["semantics"],"units":"different unit"})
        self.assertNotEqual(r["decision_sha256"],route(p,tid,b)["decision_sha256"])
        with self.assertRaises(ValueError):route(p,tid,source(url="https://example.invalid/wrong"))
        with self.assertRaises(ValueError):route(p,"not scheduled",a)

    def test_resealed_false_profile_and_decision_not_accepted_by_native_comparison(self):
        p=fixture();p["config"]["candidates"]=["recent"]
        decisions=route_all(p,source());report=run(p);raw=canonical_json(report).encode()
        def compare(d=decisions,r=raw,dpin=None,rpin=None):
            return compare_routing(d,r,source(),"recent",frozen_payload=p,
                 expected_decisions_sha256=dpin or fingerprint(d),expected_report_sha256=rpin or sha256(r).hexdigest())
        compare()
        for updates in ({"formal_gate_advanced":True,"fit_success":True,"expected_loss":0,"independent_preoutcome_timestamp":True},
                        {"train_sha256":"1"*64},{"decision_origin":"1900-01-01T00:00:00Z"},{"profile":{**decisions[0]["profile"],"admitted_train":100}},
                        {"selected_candidate":"recent" if decisions[0]["selected_candidate"]!="recent" else "empirical"},
                        {"extra":"forged"}):
            bad=deepcopy(decisions);d=bad[0];d.update(updates)
            d["decision_sha256"]=fingerprint({k:v for k,v in d.items() if k!="decision_sha256"})
            with self.assertRaisesRegex(ValueError,"decision differs"):
                compare(d=bad)
            with self.assertRaisesRegex(ValueError,"decision-set pin mismatch"):
                compare(d=bad,dpin=fingerprint(decisions))
        bad=deepcopy(report);bad["paired_rows"][0]["candidate_loss"]=-100
        bad["run_sha256"]=fingerprint({k:v for k,v in bad.items() if k!="run_sha256"})
        forgery=canonical_json(bad).encode()
        with self.assertRaisesRegex(ValueError,"original report bytes pin mismatch"):
            compare(r=forgery,rpin=sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError,"paired row identity, state, outcome or score mismatch"):
            compare(r=forgery)
        for column,value in (("candidate_state","ABSTAIN"),("outcome",1-report["paired_rows"][0]["outcome"]),
                             ("shape_sha256","0"*64),("label_available_at","1900-01-01T00:00:00Z")):
            bad=deepcopy(report);bad["paired_rows"][0][column]=value
            bad["run_sha256"]=fingerprint({k:v for k,v in bad.items() if k!="run_sha256"})
            with self.assertRaisesRegex(ValueError,"paired row"):
                compare(r=canonical_json(bad).encode())

    def test_actual_native_comparison_with_unknown_outcomes_and_fixed(self):
        p=fixture(("binary","count"))
        p["config"]["candidates"]=["recent","exponential_smoothing","seasonal_empirical","poisson_bounded"]
        report=evaluate_routing(p,source(),"recent")
        self.assertEqual(len(report["decisions"]),len(report["comparisons"]))
        self.assertTrue(any(r["all_three_paired"] for r in report["comparisons"]))
        self.assertTrue(any(r["outcome_status"]=="UNKNOWN" for r in report["comparisons"]))
        for row in report["comparisons"]:
            if row["outcome_status"]=="UNKNOWN":
                self.assertIsNone(row["routing_loss"]);self.assertFalse(row["all_three_paired"])
        self.assertEqual(sum(g["requested"] for g in report["groups"]),len(report["comparisons"]))
        self.assertFalse(report["formal_gate_advanced"])

if __name__=="__main__":unittest.main()
