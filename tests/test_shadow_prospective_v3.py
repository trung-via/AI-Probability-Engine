import copy
import unittest
from ape.prospective import seal_forecast_manifest
from ape.shadow_prospective_v3 import freeze_shadow,verify_shadow,assess_shadow,compare_shadows,MODE
from tests.test_prospective import payload

class ShadowTests(unittest.TestCase):
    def setUp(self):
        p=payload(); q=copy.deepcopy(p); q['model_sha256']='9'*64
        for x in q['targets']: x['candidate']=.6
        self.a=freeze_shadow('V2',seal_forecast_manifest(p),simulated_observed_at='2027-01-01T01:01:00Z')
        self.b=freeze_shadow('V3',seal_forecast_manifest(q),simulated_observed_at='2027-01-01T01:01:00Z')
        self.rows=[{'target_id':'t0','label':1,'revision':0,'available_at':'2027-01-03T01:00:00Z','source_sha256':'a'*64}, {'target_id':'t1','label':0,'revision':0,'available_at':'2027-01-04T01:00:00Z','source_sha256':'b'*64}]
        self.now='2027-01-06T01:00:00Z'
    def assess(self,rows=None,now=None):
        return assess_shadow(self.a,expected_sha256=self.a['shadow_sha256'],as_of=now or self.now,observations=self.rows if rows is None else rows)
    def compare(self,b=None):
        b=b or self.b
        return compare_shadows(self.a,b,v2_sha256=self.a['shadow_sha256'],v3_sha256=b['shadow_sha256'],as_of=self.now,observations=self.rows)
    def test_simulated_receipt_only(self):
        self.assertFalse(self.a['external_timestamp_verified']); self.assertEqual(self.a['mode'],MODE)
        for clock in ('2027-01-01T00:00:00Z','2027-01-02T00:00:00Z','2027-01-01T01:02:00+07:00'):
            with self.assertRaises(ValueError): freeze_shadow('V2', self.a['manifest'],simulated_observed_at=clock)
    def test_pin_prevents_model_swap_and_rehash(self):
        with self.assertRaises(ValueError): verify_shadow(self.b,expected_sha256=self.a['shadow_sha256'])
        x=copy.deepcopy(self.a);x['external_timestamp_verified']=True
        with self.assertRaises(ValueError):verify_shadow(x,expected_sha256=self.a['shadow_sha256'])
    def test_pending_and_unknown(self):
        r=self.assess(now='2027-01-03T03:00:00Z');self.assertEqual(r['state'],'NOT_DUE');self.assertIsNone(r['reconciliation'])
        r=self.assess();self.assertEqual((r['resolved_count'],r['unknown_count']),(2,2))
        self.assertEqual(self.assess([])['unknown_count'],4)
    def test_exact_duplicate_and_future_availability(self):
        first=self.assess();self.assertEqual(first,self.assess(self.rows+self.rows))
        later=dict(self.rows[0],revision=1,label=0,available_at='2027-01-07T01:00:00Z')
        self.assertEqual(first,self.assess(self.rows+[later]));self.assertEqual(first,self.assess(list(reversed(self.rows))))
    def test_revision_and_conflict(self):
        later=dict(self.rows[0],revision=1,label=0,available_at='2027-01-07T01:00:00Z')
        r=self.assess(self.rows+[later],now='2027-01-08T00:00:00Z');self.assertEqual(r['admitted'][0]['revision'],1)
        self.assertNotEqual(r['assessment_sha256'],self.assess()['assessment_sha256'])
        with self.assertRaises(ValueError):self.assess(self.rows+[dict(self.rows[0],label=0)])
        with self.assertRaises(ValueError):self.assess(self.rows+[dict(self.rows[0],revision=1,available_at='2027-01-03T00:30:00Z')])
    def test_wrong_clock_and_foreign(self):
        with self.assertRaises(ValueError):self.assess(now='2027-01-01T00:00:00Z')
        with self.assertRaises(ValueError):self.assess([dict(self.rows[0],available_at='2027-01-02T23:59:59Z')])
        with self.assertRaises(ValueError):self.assess([dict(self.rows[0],target_id='unknown')])
    def test_shadow_projection_is_not_native_dashboard_receipt(self):
        from ape.dashboard import summarize_receipts
        r=self.assess(); p=r['reconciliation'];self.assertEqual(p['mode'],MODE)
        self.assertNotIn('receipt',p);self.assertNotIn('disposition',p)
        self.assertEqual(len(p['native_receipt_sha256']),64)
        with self.assertRaises(ValueError):summarize_receipts([p])
    def test_matched_compared_separate_models(self):
        r=self.compare();self.assertEqual(r['v2']['resolved_count'],2);self.assertEqual(r['v3']['resolved_count'],2)
        self.assertNotEqual(r['v2']['reconciliation']['scores']['candidate'],r['v3']['reconciliation']['scores']['candidate'])
        self.assertEqual(r,self.compare())
        p=payload();p['targets'][0]['baseline']=.2;p['model_sha256']='9'*64
        c=freeze_shadow('V3',seal_forecast_manifest(p),simulated_observed_at='2027-01-01T01:01:00Z')
        with self.assertRaises(ValueError):self.compare(c)
        c=freeze_shadow('V3',self.a['manifest'],simulated_observed_at='2027-01-01T01:01:00Z')
        with self.assertRaises(ValueError):self.compare(c)

if __name__=='__main__': unittest.main()

