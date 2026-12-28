import unittest
from datetime import date,timedelta
from ape import probability_candidate_v1 as c
def history():
 start=date(2018,1,1)
 return [{"origin":(start+timedelta(days=7*i)).isoformat(),"available_at":(start+timedelta(days=7*i+3)).isoformat(),"label":int(i%4==0)} for i in range(100)]
class CandidateTests(unittest.TestCase):
 def test_p_and_pins(self):
  x=c.candidate_probability(history(),"2020-01-01")
  self.assertTrue(0<x["p"]<1);self.assertIn(x["model"],c.MODELS)
  self.assertLessEqual(x["dev_last_availability"],x["cal_first_origin"])
  self.assertEqual(x,c.candidate_probability(history(),"2020-01-01"))
 def test_no_query_or_future_label(self):
  h=history()
  for bad in ([*h,{"origin":"2020-01-01","available_at":"2020-01-02","label":1}],
              [*h[:-1],{**h[-1],"available_at":"2020-01-02"}],
              [*h[:-1],{**h[-1],"label":True}],
              [*h[:-1],h[-2]]):
   with self.assertRaises(ValueError):c.candidate_probability(bad,"2020-01-01")
 def test_insufficient(self):
  self.assertIsNone(c.candidate_probability(history()[:12],"2020-01-01")["p"])
 def test_dynamic(self):
  w=c.fixed_weights(dict(zip(c.MODELS,[.1,.2,.3])))
  x=c.dynamic_weights(w,[dict(zip(c.MODELS,[1.,0.,1.]))])
  self.assertAlmostEqual(sum(w.values()),1);self.assertAlmostEqual(sum(x.values()),1);self.assertGreater(x["recent8"],w["recent8"])
  self.assertEqual(c.dynamic_weights(w,[]),w)
 def test_diagnostics_routing(self):
  d=c.diagnostics(history(),"2020-01-01")
  self.assertEqual(d["n"],100);self.assertEqual(d["positive"],25)
  self.assertIn(c.routed_model(d),c.MODELS)

