import unittest, copy
from ape.core import fingerprint
from ape.research_memory import seal_research_memory
from ape.hypothesis_graph_v1 import propose_hypotheses,formula_review,CRITIC,METRICS
from test_research_loop_v3 import memory_fixture

def packet():
 return dict(family="COUNT",method="compare",cohort="new",dataset_sha256="1"*64,
 feature_sha256="2"*64,model_sha256="3"*64,experiment_sha256="4"*64,protocol_sha256="5"*64,
 evidence_sha256="6"*64,paired_count=100,metrics=dict(dispersion_ratio=2,class_loss_gap=.1,
 drift_delta=.2,cycle_loss_gain=.02,coverage_gap=-.15,transfer_loss_delta=.3),
 critics={k:True for k in CRITIC},scope="DEVELOPMENT_DIAGNOSTIC",cost_units=2,
 material_novelty=True,novelty_reason="New independent source requested, not yet verified")
def project(m,ps):
 return propose_hypotheses(m,ps,expected_memory_sha256=m["memory_sha256"],
                            expected_observation_sha256s=[fingerprint(p) for p in ps])
class GraphTests(unittest.TestCase):
 def setUp(self): self.m=memory_fixture();self.p=packet()
 def test_all_rules_read_only_and_null(self):
  g=project(self.m,[self.p]); self.assertEqual(len(g["hypotheses"]),6)
  self.assertEqual({n["kind"] for n in g["nodes"]},{"DATASET","FEATURE","MODEL","EXPERIMENT","EVIDENCE","OBSERVATION","PROTOCOL","HYPOTHESIS"})
  self.assertTrue(all(h["status"]=="NEW_ADVISORY" and not h["execution_authorized"] for h in g["hypotheses"]))
  self.assertEqual(g,project(self.m,[self.p]))
  self.p["metrics"]={k:None for k in METRICS};self.p["paired_count"]=0
  self.assertEqual(project(self.m,[self.p])["hypotheses"],[])
 def test_exact_pin_and_no_auth_fields(self):
  pin=fingerprint(self.p);self.p["paired_count"]=99
  with self.assertRaises(ValueError):propose_hypotheses(self.m,[self.p],expected_memory_sha256=self.m["memory_sha256"],expected_observation_sha256s=[pin])
  with self.assertRaises(ValueError):propose_hypotheses(self.m,[self.p],expected_memory_sha256="0"*64,expected_observation_sha256s=[fingerprint(self.p)])
  self.p["execute_now"]=True
  with self.assertRaises(ValueError): project(self.m,[self.p])
 def test_duplicate_reseal_and_order(self):
  p2=copy.deepcopy(self.p);p2.update(method="renamed",novelty_reason="resealed")
  with self.assertRaises(ValueError):project(self.m,[self.p,p2])
  p2.update(dataset_sha256="7"*64,experiment_sha256="8"*64)
  self.assertEqual(project(self.m,[self.p,p2]),project(self.m,[p2,self.p]))
 def test_duplicate_existing_memory(self):
  m=copy.deepcopy(self.m);m.pop("memory_sha256")
  m["records"][0].update(family="COUNT",method="compare:dispersion",cohort="new")
  m=seal_research_memory(m)
  self.p["material_novelty"]=False
  g=project(m,[self.p]);h=next(h for h in g["hypotheses"] if h["rule"]=="dispersion")
  self.assertEqual(h["status"],"REVIEW_DUPLICATE");self.assertEqual(h["duplicate_replay"]["research_id"],"P97")
  self.assertTrue(any(e["relation"]=="PRIOR_REFERENCE_NOT_CAUSAL_PROOF" for e in g["edges"]))
  self.p["material_novelty"]=True
  h=next(h for h in project(m,[self.p])["hypotheses"] if h["rule"]=="dispersion")
  self.assertEqual(h["status"],"CRITIC_REVIEW")
 def test_critic_and_invalid_values(self):
  self.p["critics"]["no_leakage"]=False;self.p["critics"]["independent_counterevidence"]=None
  g=project(self.m,[self.p])
  self.assertTrue(all(h["status"]=="CRITIC_REVIEW" and "no_leakage" in h["adverse_critic_flags"] for h in g["hypotheses"]))
  self.p["paired_count"]=0
  with self.assertRaises(ValueError):project(self.m,[self.p])
 def test_formula_review_retains_counterevidence(self):
  r=dict(formula_sha256="1"*64,domain="synthetic",regime="anti marker",sample_count=48,
   state_available_before_outcome=True,state_uncertainty="UNCERTAIN",drift_observed=True,
   consecutive_adverse_batches=2,paired_delta=.07,evidence_sha256="2"*64,
   counterevidence_sha256s=["3"*64],sensitivity="marker reversal",scope="SYNTHETIC_OFFLINE")
  x=formula_review(r,expected_report_sha256=fingerprint(r))
  self.assertEqual(x["disposition"],"REVIEW_REQUIRED")
  self.assertEqual(x["report"]["counterevidence_sha256s"],["3"*64])
  self.assertFalse(x["default_changed"]);self.assertIn("ADVERSE_OR_PERSISTENT_LOSS",x["review_reasons"])
  h=fingerprint(r);r["paired_delta"]=-.1
  with self.assertRaises(ValueError):formula_review(r,expected_report_sha256=h)
if __name__=="__main__":unittest.main()
