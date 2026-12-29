import copy,unittest
from ape.core import fingerprint
from ape.research_console_v2 import validate_paired_display,answer_text
from ape.paired_probability_v1 import RESEARCH_MODELS,CATALOG_COST,CATALOG_PROVENANCE,catalog_definitions

def seal(obj,key):
 obj.pop(key,None);obj[key]=fingerprint(obj);return obj

def fixture():
 event={'place':'BER','origin':'2023-01-01','timezone':'UTC','aggregation':'daily','horizon':1};eid=fingerprint(event);family=fingerprint({k:v for k,v in event.items() if k!='origin'});cutoff='2023-01-01T00:00:00Z'
 models={'empirical':.4,'recent8_raw':.7,'shrink_recent8':.475,'seasonal_doy_45':.35};scores={'empirical':.2,'recent8_raw':.24,'shrink_recent8':.201,'seasonal_doy_45':.18};hist='a'*64
 c=seal({'version':'APE.SampledDailyModelCatalog.v1','frequency':'SAMPLED_DAILY_EVENT','timezone':'UTC','horizon':1,'origin':event['origin'],'history_sha256':hist,'cost':CATALOG_COST,'provenance':CATALOG_PROVENANCE,'models':catalog_definitions(98,12),'model_probabilities':models},'catalog_sha256')
 held={'empirical':{'brier':.2},'recent8_raw':{'brier':.25},'recent8_calibrated':{'brier':.3},'shrink_recent8':{'brier':.22},'seasonal_doy_45':{'brier':.21}}
 sel=seal({'version':'APE.QuestionResearchSelection.v1','event_id':eid,'source_sha256':'s','source_snapshot_sha256':'snap','receipt_id':'r','checkpoint_sha256':'c','as_of':cutoff,'available_at':'2022-12-28T00:00:00Z','horizon':1,'availability_proxy_days':14,'model_probabilities':{**models,'recent8_calibrated':.6},'model_catalog':c,'selected_model_id':'seasonal_doy_45','selected_p':.35,'reason':'DEV_MDE_MET','selection_n':24,'selection_brier':scores,'minimum_development_gain':.01,'query_season_n':12,'query_season_fallback':False,'validation':{'n':12,'positive':5,'per_model':held,'is_held_not_selection':True}},'selection_sha256')
 on=seal({'schema':'APE.PairedMemory.v2','event_id':eid,'family':family,'source_sha256':'s','snapshot_sha256':'snap','frequency':'SAMPLED_DAILY_EVENT','as_of':event['origin'],'mode':'SELECTIVE','fixed_at':None,'query_label_used':False,'automatic_dispatch':False,'evidence_scope':'retrospective_reconstructed_OOS_not_native_issued_receipt','called':True,'router_model':'seasonal_doy_45','used_model':'seasonal_doy_45','history_sha256':hist,'p_before':.35,'p_after':.35,'p_changed':False,'decision_changed':False,'reason':'ROUTER_ALREADY_SELECTED','model_catalog':c,'catalog_sha256':c['catalog_sha256'],'model_probabilities':models,'selection_brier':scores,'dev_brier':scores},'route_sha256')
 off=seal(dict(on,mode='NONE',called=False,reason='MODE_DISABLED'),'route_sha256');mem={'status':'CALLED','reason':on['reason'],'decision_changed':False,'p_before':.35,'p_after':.35,'on_route':on,'off_route':off}
 pair=seal({'status':'PAIRED','p_baseline':.4,'p_candidate':.6,'candidate_raw_p':.7,'reason':None,'event_sha256':eid,'receipt_id':'r','checkpoint_sha256':'c','source_sha256':'s','source_snapshot_sha256':'snap','query_history_sha256':hist,'n':98,'cutoff':cutoff,'data_availability_proxy_days':14,'query_label_used':False,'research_selection':sel,'memory':mem,'calibration':{'n':24},'validation':{'n':12,'positive_count':5,'baseline_brier':.2,'candidate_raw_brier':.25,'candidate_brier':.3}},'pair_sha256')
 return {'status':'PAIRED','probability':.4,'n':98,'event':event,'as_of':cutoff,'source':{'normalized':{'sha256':'s'}},'job':{'receipt_id':'r','checkpoint':{'checkpoint_sha256':'c','status':'COMPLETE','receipts':{'j':'r'}}},'paired_probability':pair}

class CommonDisplay(unittest.TestCase):
 def test_common_render(self):
  o=fixture();validate_paired_display(o);self.assertIn('seasonal_doy_45 35.0000%',answer_text(o))
 def test_independent_route_mutations(self):
  for mode in ('on_route','off_route'):
   for k,v in [('catalog_sha256','wrong'),('model_probabilities',{'empirical':.4}),('selection_brier',{'empirical':.2}),('dev_brier',{}),('router_model','empirical'),('p_before',.4),('history_sha256','b'*64),('schema','APE.PairedMemory.v1'),('schema',[])]:
    o=fixture();p=o['paired_probability'];r=p['memory'][mode];r[k]=v;seal(r,'route_sha256');seal(p,'pair_sha256');
    with self.subTest(mode=mode,key=k),self.assertRaises(ValueError):validate_paired_display(o)
 def test_catalog_downgrade_and_definition(self):
  for k,v in [('horizon',True),('origin','2023-01-02'),('model_probabilities',{}),('models',[]),('timezone','ICT'),('history_sha256','b'*64),('cost','paid'),('provenance','authenticated live')]:
   o=fixture();p=o['paired_probability'];s=p['research_selection'];s['model_catalog'][k]=v;seal(s['model_catalog'],'catalog_sha256');seal(s,'selection_sha256');seal(p,'pair_sha256');
   with self.subTest(key=k),self.assertRaises(ValueError):validate_paired_display(o)
  o=fixture();p=o['paired_probability'];
  for name in ('on_route','off_route'):p['memory'][name]['schema']='APE.PairedMemory.v1';seal(p['memory'][name],'route_sha256')
  seal(p,'pair_sha256');self.assertRaises(ValueError,validate_paired_display,o)
if __name__=='__main__':unittest.main()
