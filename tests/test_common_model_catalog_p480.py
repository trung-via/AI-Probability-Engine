import unittest
from datetime import date,timedelta
from ape.paired_memory_v1 import route,COMMON_SCHEMA,COMMON_MODELS
from ape.paired_probability_v1 import model_catalog,_research_probs,RESEARCH_MODELS
from ape.core import fingerprint

class CommonCatalogTests(unittest.TestCase):
 def rows(self,n=100):
  a=date(2019,1,1);return [dict(origin=str(a+timedelta(days=11*i)),available_at=str(a+timedelta(days=11*i+3)),label=int((a+timedelta(days=11*i)).month in range(5,10))) for i in range(n)]
 def test_catalog_and_memory_exact(self):
  h=self.rows();t='2022-07-01';c=model_catalog(h,t)
  self.assertEqual(tuple(c['model_probabilities']),RESEARCH_MODELS);self.assertEqual(COMMON_MODELS,RESEARCH_MODELS)
  scores=dict(zip(RESEARCH_MODELS,(.3,.4,.35,.1)))
  kwargs=dict(event_id='x',family='event',source_sha256='a'*64,snapshot_sha256='b'*64,catalog='COMMON',selection_brier=scores)
  off=route(h,t,mode='NONE',**kwargs);on=route(h,t,mode='SELECTIVE',**kwargs)
  self.assertEqual(off['schema'],COMMON_SCHEMA);self.assertEqual(off['model_catalog'],c);self.assertEqual(on['model_catalog'],c)
  self.assertEqual(off['dev_brier'],scores);self.assertEqual(on['dev_brier'],scores);self.assertEqual(off['router_model'],'seasonal_doy_45');self.assertEqual(off['p_after'],on['p_before']);self.assertEqual(off['p_after'],c['model_probabilities']['seasonal_doy_45'])
  self.assertEqual(c['catalog_sha256'],fingerprint({k:v for k,v in c.items() if k!='catalog_sha256'}))
 def test_maturity_invalid(self):
  h=self.rows();h[-1]['available_at']='2022-07-02'
  with self.assertRaises(ValueError):model_catalog(h,'2022-07-01')
 def test_season_target_day_and_fallback(self):
  h=[dict(origin='2020-01-31',available_at='2020-02-03',label=1)]
  c=model_catalog(h,'2021-01-31');self.assertEqual(c['models'][-1]['fit_n'],1);self.assertEqual(c['models'][-1]['reason'],'EMPIRICAL_FALLBACK')
  self.assertEqual(c['model_probabilities']['empirical'],c['model_probabilities']['seasonal_doy_45'])
 def test_legacy_retains_two_model_roster(self):
  h=self.rows();x=route(h,'2022-07-01',event_id='x',family='event',source_sha256='a'*64,snapshot_sha256='b'*64,mode='SELECTIVE');self.assertEqual(x['schema'],'APE.PairedMemory.v1');self.assertEqual(set(x['dev_brier']),{'empirical','recent8_raw'})
