import math
import unittest
from copy import deepcopy
from ape.core import fingerprint
from ape.expert_ensemble_v1 import OfflineExpertEnsemble


def t(d):
    return f"2020-01-{d:02}T00:00:00Z"


def receive(e,pid,at,seen,value=1,version="1",prior=None):
    return e.receive({"prediction_id":pid,"label_version":version,"supersedes":prior,
                      "available_at":t(at),"value":value},t(seen))


class EnsembleTests(unittest.TestCase):
    def new(self):
        return OfflineExpertEnsemble(["C","M","N"],"C",2.0,.1)

    def test_maturity_weight_update_and_missing(self):
        e=self.new()
        a=e.predict("a",t(1),t(2),{"C":.25,"M":.75,"N":None})
        self.assertAlmostEqual(a["issued_probabilities"]["EXP"],.5)
        receive(e,"a",3,4)
        b=e.predict("b",t(4),t(5),{"C":.25,"M":.75,"N":None})
        self.assertEqual(a["effective_weights"],b["effective_weights"])
        c=e.predict("c",t(5),t(6),{"C":.25,"M":.75,"N":None})
        expected=1/(1+math.exp(-1))
        self.assertAlmostEqual(c["effective_weights"]["EXP"]["M"],expected)
        trace=e.weight_trace(t(5))["trace"][0]
        self.assertAlmostEqual(trace["before"]["EXP"]["N"],1/3)
        self.assertAlmostEqual(trace["after"]["EXP"]["N"],1/3)
        self.assertIsNone(trace["expert_brier"]["N"])
        self.assertEqual(len(c["effective_weights"]["EXP"]),2)

    def test_prefix_invariant_and_revision_no_update(self):
        e=self.new();p={"C":.25,"M":.75,"N":.5}
        a=e.predict("a",t(1),t(2),p)
        b=e.predict("b",t(2),t(3),p)
        receive(e,"b",3,4,0)
        q=e.predict("c",t(4),t(5),p)
        cp=e.checkpoint()
        a1=OfflineExpertEnsemble.restore(cp);a2=OfflineExpertEnsemble.restore(cp)
        receive(a1,"a",3,5,1);receive(a2,"a",3,5,0)
        x1=a1.predict("d",t(5),t(6),p);x2=a2.predict("d",t(5),t(6),p)
        self.assertEqual(x1,x2)
        y1=a1.predict("e",t(6),t(7),p);y2=a2.predict("e",t(6),t(7),p)
        self.assertNotEqual(y1["issued_probabilities"]["EXP"],y2["issued_probabilities"]["EXP"])
        before=a1.weight_trace(t(7))
        receive(a1,"a",3,7,1)
        receive(a1,"a",7,8,0,"2","1")
        self.assertEqual(a1.weight_trace(t(9)),before)
        self.assertEqual(a1.revision_sensitivity(t(9))["a"]["label"]["value"],0)
        self.assertEqual(a1.scores(t(9))["matched"],2)
        self.assertEqual(a1.scores(t(9))["complete_expert_matched"],2)
        self.assertEqual([x["prediction_id"] for x in before["trace"]],["b","a"])

    def test_fixed_share_rebounds_and_single_active(self):
        e=OfflineExpertEnsemble(["C","M"],"C",5,1)
        p={"C":.01,"M":.99}
        e.predict("x",t(1),t(2),p);receive(e,"x",2,3)
        d=e.predict("y",t(4),t(5),p)
        self.assertAlmostEqual(d["effective_weights"]["FIXED_SHARE"]["M"],.5)
        self.assertGreater(d["effective_weights"]["EXP"]["M"],.99)
        a=e.predict("z",t(5),t(6),{"C":.4,"M":None})
        for v in a["issued_probabilities"].values():self.assertAlmostEqual(v,.4)

    def test_positive_subnormal_share_does_not_underflow_log(self):
        e=OfflineExpertEnsemble(["C","M"],"C",1,5e-324)
        e.predict("a",t(1),t(2),{"C":.25,"M":.75})
        receive(e,"a",2,3,1)
        p=e.predict("b",t(4),t(5),{"C":.25,"M":.75})
        self.assertAlmostEqual(sum(p["effective_weights"]["FIXED_SHARE"].values()),1)
        self.assertAlmostEqual(p["issued_probabilities"]["EXP"],p["issued_probabilities"]["FIXED_SHARE"])

    def test_restore_rejects_resealed_prediction_weight_tamper(self):
        e=self.new();p={"C":.25,"M":.75,"N":.5}
        e.predict("a",t(1),t(2),p);receive(e,"a",2,3)
        e.predict("b",t(4),t(5),p)
        cp=e.checkpoint()
        self.assertEqual(OfflineExpertEnsemble.restore(cp).checkpoint(),cp)
        tam=deepcopy(cp);j=tam["journal"];q=j["events"][2]["prediction"]
        q["effective_weights"]["EXP"]={"C":1};q["issued_probabilities"]["EXP"]=.25
        q["prediction_sha256"]=fingerprint({k:v for k,v in q.items() if k!="prediction_sha256"})
        j["sha256"]=fingerprint({k:v for k,v in j.items() if k!="sha256"})
        tam["sha256"]=fingerprint({k:v for k,v in tam.items() if k!="sha256"})
        with self.assertRaises(ValueError):OfflineExpertEnsemble.restore(tam)

    def test_config_and_missing_baseline_rejected(self):
        for args in [(["A","A"],"A",1,.1),(["A"],"Z",1,.1),(["A"],"A",float('nan'),.1),
                     (["A"],"A",1,-1)]:
            with self.assertRaises(ValueError):OfflineExpertEnsemble(*args)
        e=self.new()
        for p in [{"C":None,"M":.2,"N":.3},{"C":1,"M":float('inf'),"N":None},
                  {"C":1,"N":.3},{"C":True,"M":.2,"N":.3}]:
            with self.assertRaises(ValueError):e.predict("x",t(1),t(2),p)
        self.assertEqual(e.checkpoint()["journal"]["events"],[])

    def test_unknown_offset_rejected_across_ensemble_queries(self):
        e=self.new(); probs={"C":.25,"M":.75,"N":None}
        invalid="2020-01-01T00:00:00-00:00"
        for method in (e.weight_trace,e.pending,e.scores,e.revision_sensitivity):
            with self.assertRaises(ValueError):method(invalid)
        with self.assertRaises(ValueError):e.predict("x",invalid,t(2),probs)
        with self.assertRaises(ValueError):e.predict("x",t(1),"2020-01-02T00:00:00-00:00",probs)
        self.assertEqual(e.checkpoint()["journal"]["events"],[])
        e.predict("x",t(1),t(2),probs)
        before=e.checkpoint()
        with self.assertRaises(ValueError):e.receive({"prediction_id":"x","label_version":"1","supersedes":None,
                                                      "available_at":"2020-01-03T00:00:00-00:00","value":1},t(4))
        with self.assertRaises(ValueError):e.receive({"prediction_id":"x","label_version":"1","supersedes":None,
                                                      "available_at":t(3),"value":1},"2020-01-04T00:00:00-00:00")
        self.assertEqual(e.checkpoint(),before)
        receive(e,"x",3,4,1)
        for method in (e.weight_trace,e.pending,e.scores,e.revision_sensitivity):
            with self.assertRaises(ValueError):method(invalid)
            self.assertEqual(method(t(5)),method("2020-01-05T07:00:00+07:00"))
        self.assertEqual(e.weight_trace(t(4))["trace"],[])
        self.assertEqual(e.scores(t(5))["matched"],1)

    def test_native_catalog_opt_in_strict_cutoff(self):
        from ape.expert_ensemble_v1 import catalog_expert_probabilities
        from ape.paired_probability_v1 import model_catalog
        from ape.paired_memory_v1 import route
        history=[{"origin":"2019-01-01","available_at":"2019-01-03","label":1},
                 {"origin":"2019-01-02","available_at":"2019-01-04","label":0}]
        origin="2020-01-01"
        x=catalog_expert_probabilities(history,origin)
        c=model_catalog(history,origin)
        self.assertEqual(x["catalog"],c)
        self.assertFalse(x["automatic_dispatch"])
        self.assertEqual(x["expert_probabilities"],c["model_probabilities"])
        old=route(history,origin,event_id="x",family="event",source_sha256="a"*64,snapshot_sha256="b"*64,mode="NONE")
        e=OfflineExpertEnsemble(list(x["expert_probabilities"]),"empirical",1,.05)
        p=e.predict("catalog-1","2020-01-01T00:00:00Z","2020-01-02T00:00:00Z",x["expert_probabilities"])
        self.assertEqual(p["issued_probabilities"]["C"],c["model_probabilities"]["empirical"])
        self.assertEqual(old,route(history,origin,event_id="x",family="event",source_sha256="a"*64,snapshot_sha256="b"*64,mode="NONE"))
        history[-1]["available_at"]=origin
        with self.assertRaises(ValueError):catalog_expert_probabilities(history,origin)

    def test_scores_complete_regret_and_adverse(self):
        e=self.new();e.predict("a",t(1),t(2),{"C":.8,"M":0,"N":.5})
        e.predict("b",t(2),t(3),{"C":.8,"M":None,"N":.5})
        receive(e,"a",2,4);receive(e,"b",3,5)
        s=e.scores(t(6));self.assertEqual(s["matched"],2);self.assertEqual(s["complete_expert_matched"],1)
        self.assertEqual(s["best_fixed_complete"],"C");self.assertEqual(s["participation"]["M"],.5)
        self.assertEqual(s["policy"]["EQUAL"]["adverse_vs_C"],2)
        self.assertAlmostEqual(s["policy"]["C"]["regret_sum_vs_best_fixed_complete"],0)
        self.assertGreater(s["policy"]["EQUAL"]["regret_sum_vs_best_fixed_complete"],0)


if __name__=="__main__":
    unittest.main()
