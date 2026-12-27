import copy, unittest
from ape.core import fingerprint
from ape.algorithm_walk_v3 import demo_fixture, run as run3
from ape.walk_forward import run as run2
from ape.shadow_walk_v3 import freeze_pair, assess_pair
from ape.shadow_prospective_v3 import MODE
from ape.dashboard import summarize_receipts

def actual_fixture():
    d=demo_fixture()
    d["targets"]=[r for r in d["targets"] if r["series_id"]=="binary" and r["horizon_seconds"]==86400]
    tids={r["target_id"] for r in d["targets"]}
    d["observations"]=[r for r in d["observations"] if r["target_id"] in tids]
    v2=copy.deepcopy(d);del v2["algorithm_options"];v2["config"]["candidates"]=["recent"]
    d["config"]["candidates"]=["seasonal_empirical","beta_binomial"]
    a,b=run2(v2),run3(d)
    t=a["issuances"][0]["source"]["target"]
    args={"v2_sha256":a["run_sha256"],"v3_sha256":b["run_sha256"],
          "v2_config_sha256":fingerprint(a["protocol"]["config"]),
          "v3_config_sha256":fingerprint(b["protocol"]["config"]),
          "v2_candidate":"recent","v3_candidate":"seasonal_empirical",
          "target_id":t["target_id"],"simulated_observed_at":"2024-01-09T00:30:00Z"}
    return a,b,args

class ShadowWalkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a,cls.b,cls.args=actual_fixture()
    def freeze(self,**kw):
        return freeze_pair(self.a,self.b,**{**self.args,**kw})
    def test_actual_model_and_context(self):
        x=self.freeze()
        p=self.b["issuances"][0]["forecasts"][1]["prediction"]
        self.assertEqual(x["v3"]["manifest"]["model_sha256"],p["model_sha256"])
        self.assertEqual(x["v3"]["manifest"]["targets"][0]["candidate"],p["distribution"]["p"])
        self.assertEqual(x["mode"],MODE)
        self.assertFalse(x["v3"]["external_timestamp_verified"])
        self.assertNotEqual(x["v2"]["manifest"]["model_sha256"],x["v3"]["manifest"]["model_sha256"])
    def test_wrong_pins_wrong_mode_fallback(self):
        for kw in ({"v3_sha256":"0"*64},{"v3_config_sha256":"1"*64},
                   {"v3_candidate":"beta_binomial"},{"v3_candidate":"recent"},
                   {"simulated_observed_at":"2024-01-09T01:00:00Z"}):
            with self.assertRaises(ValueError):self.freeze(**kw)
        b=copy.deepcopy(self.b);b["protocol"]["provenance"]["source_url"]="real-private"
        with self.assertRaises(ValueError):freeze_pair(self.a,b,**self.args)
    def test_resolution_and_revision(self):
        x=self.freeze();pin=x["bridge_sha256"];tid=self.args["target_id"]
        def score(rows,now="2024-01-11T00:00:00Z"):
            return assess_pair(x,expected_sha256=pin,as_of=now,observations=rows)
        r={"target_id":tid,"label":1,"revision":0,"available_at":"2024-01-10T01:00:00Z","source_sha256":"a"*64}
        self.assertEqual(score([],now="2024-01-09T12:00:00Z")["v3"]["state"],"NOT_DUE")
        self.assertEqual(score([])["v3"]["unknown_count"],1)
        first=score([r]);self.assertEqual(first,score([r,r]))
        self.assertEqual(first,score([r,dict(r,revision=1,label=0,available_at="2024-01-12T00:00:00Z")]))
        newer=score([r,dict(r,revision=1,label=0,available_at="2024-01-12T00:00:00Z")],"2024-01-13T00:00:00Z")
        self.assertNotEqual(newer["comparison_sha256"],first["comparison_sha256"])
        with self.assertRaises(ValueError):score([r,dict(r,label=0)])
        with self.assertRaises(ValueError):summarize_receipts([first["v3"]["reconciliation"]])
        tampered=copy.deepcopy(x);tampered["v3"]["manifest"]["model_sha256"]="f"*64
        with self.assertRaises(ValueError):assess_pair(tampered,expected_sha256=pin,as_of="2024-01-11T00:00:00Z",observations=[r])
if __name__=="__main__":unittest.main()
