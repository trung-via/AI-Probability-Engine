import unittest
from ape.sequential_research_memory import seal_finding,retrieve_findings
class Findings(unittest.TestCase):
    def make(self,i,status='PROMISING',domain='rain',scope='grid',when='2020-01-01T00:00:00Z',supersedes=None):
        return seal_finding(dict(finding_id=i,domain=domain,scope=scope,mechanism='residual',status=status,evidence_sha256='a'*64,available_at=when,reason='research only',supersedes=supersedes))
    def test_strict_cutoff_and_scope(self):
        rows=[self.make('a'),self.make('b','REJECTED'),self.make('c',domain='electricity'),self.make('d',scope='station'),self.make('future',when='2020-01-02T00:00:00Z')]
        r=retrieve_findings(rows,'rain','grid','residual','2020-01-02T00:00:00Z')
        self.assertEqual([x['finding_id'] for x in r['exact']],['a','b']);self.assertTrue(r['conflicting_exact']);self.assertEqual(r['transfer'][0]['status'],'HYPOTHESIS');self.assertNotIn('evidence_sha256',r['transfer'][0]);self.assertNotIn('probability',r['transfer'][0]);self.assertIn(['future','NOT_AVAILABLE'],r['rejected']);self.assertIn(['d','SCOPE_MISMATCH'],r['rejected']);self.assertFalse(r['automatic_dispatch'])
        self.assertFalse(retrieve_findings(rows,'rain','grid','residual','2020-01-02T00:00:00Z',enabled=False)['exact'])
    def test_supersession_and_immutable(self):
        a=self.make('a');b=self.make('b','REJECTED',when='2020-01-02T00:00:00Z',supersedes='a');r=retrieve_findings([a,b],'rain','grid','residual','2020-01-03T00:00:00Z');self.assertEqual([x['finding_id'] for x in r['exact']],['b']);self.assertIn(['a','SUPERSEDED'],r['rejected']);self.assertEqual(a['status'],'PROMISING')
        r=retrieve_findings([a,b],'rain','grid','residual','2020-01-02T00:00:00Z');self.assertEqual(r['exact'][0]['finding_id'],'a')
        for rows in ([a,{**a,'reason':'forged'}],[a,self.make('a','REJECTED')],[self.make('b',supersedes='missing')],[a,self.make('b',domain='energy',when='2020-01-02T00:00:00Z',supersedes='a')]):
            with self.assertRaises(ValueError):retrieve_findings(rows,'rain','grid','residual','2020-01-03T00:00:00Z')
if __name__=='__main__':unittest.main()
