import unittest,datetime as d
from ape.paired_memory_v1 import route
from ape.core import fingerprint
D=d.date;T=d.timedelta
class PairedMemory(unittest.TestCase):
 def rows(self,n=90):
  a=D(2018,1,1)
  return [dict(origin=str(a+T(days=14*i)),available_at=str(a+T(days=14*i+3)),label=int(i%5<2)) for i in range(n)]
 def call(self,rows,**kw):
  return route(rows,"2023-01-01",event_id="x",family="event",source_sha256="a"*64,snapshot_sha256="b"*64,**kw)
 def test_no_memory_and_short(self):
  x=self.call(self.rows(),mode="NONE");self.assertFalse(x["called"]);self.assertEqual(x["p_before"],x["p_after"])
  x=self.call(self.rows(10));self.assertFalse(x["called"]);self.assertIsNone(x["p_after"])
 def test_bound_deterministic(self):
  x=self.call(self.rows(),fixed_at="2022-01-01");self.assertTrue(x["called"]);self.assertEqual(x,self.call(self.rows(),fixed_at="2022-01-01"))
  self.assertEqual(x["route_sha256"],fingerprint({k:v for k,v in x.items() if k!="route_sha256"}));self.assertIn(x["used_model"],("empirical","recent8_raw"))
  self.assertFalse(x["query_label_used"])
 def test_invalid_future_or_frequency(self):
  with self.assertRaises(ValueError):self.call(self.rows(),fixed_at="2024-01-01")
  with self.assertRaises(ValueError):self.call(self.rows(),frequency="MONTHLY")
  a=self.rows();a[-1]["available_at"]="2024-01-01"
  with self.assertRaises(ValueError):self.call(a)
 def test_source_binding(self):
  x=self.call(self.rows(),fixed_at="2022-01-01"); y=route(self.rows(),"2023-01-01",event_id="x",family="event",source_sha256="c"*64,snapshot_sha256="b"*64,fixed_at="2022-01-01")
  self.assertNotEqual(x["memory_snapshot_sha256"],y["memory_snapshot_sha256"])
