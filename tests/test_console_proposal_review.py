import copy,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from ape import probability_question_v2 as q
from ape.research_console_v2 import review_console_proposal,main

Q='Xac suat nhiet do trung binh Bern UTC ngay mai > 11.421 C tai 2023-06-18?'
U='Doi nguong thanh 14.527 C'
P={'operation':'SET','canonical_question':Q.replace('11.421','14.527')}

class ConsoleProposal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.file=self.root/'proposal.json'
        self.prior=q.begin_dialogue(Q)
    def envelope(self,prior=None,utterance=U,proposal=P):
        return {'schema':q.SEMANTIC_REVIEW_V2_SCHEMA,'utterance':utterance,'proposal':dict(proposal),
                'prior_dialogue':prior,'expected_prior_state_id':prior['state_id'] if prior else None,
                'field_evidence':[{'field':'threshold','quote':'14.527 C'}]}
    def write(self,env):self.file.write_text(json.dumps(env),encoding='utf8')
    def review(self,utterance=U,prior=None):return review_console_proposal(self.file,utterance=utterance,dialogue=prior)
    def no_effect(self,r):
        self.assertFalse(r['automatic_dispatch']);self.assertFalse(r['semantic_grounding_verified'])
        for k in ('probability','job','confirmation_id'):self.assertIsNone(r[k])
        self.assertNotIn('preview',r);self.assertNotEqual(r['status'],'READY_TO_CONFIRM')
    def test_valid_prior_exact_and_initial(self):
        for prior in (None,self.prior):
            self.write(self.envelope(prior));before=copy.deepcopy(prior)
            result=self.review(prior=prior);self.no_effect(result)
            self.assertEqual(result,q.review_model_intent_v2(self.envelope(prior)))
            self.assertEqual(prior,before)
    def test_stale_and_wrong_utterance(self):
        self.write(self.envelope(self.prior))
        for prior,utterance in ((None,U),(q.dialogue_turn(self.prior,'doi nguong thanh 16 C'),U),(self.prior,U+' ')):
            with self.assertRaises(ValueError):self.review(utterance,prior)
        altered=self.envelope(self.prior);altered['prior_dialogue']=copy.deepcopy(self.prior)
        altered['prior_dialogue']['preview']['event']['horizon']=True
        self.write(altered)
        with self.assertRaises(ValueError):self.review(prior=self.prior)
        altered=self.envelope(self.prior);altered['expected_prior_state_id']='0'*64;self.write(altered)
        with self.assertRaises(ValueError):self.review(prior=self.prior)
    def test_cancelled_state_and_negation(self):
        killed=q.dialogue_turn(self.prior,'Huy cau hoi');self.write(self.envelope(killed))
        r=self.review(prior=killed);self.no_effect(r);self.assertEqual(r['status'],'BLOCKED_CANCELLED_STATE')
        u='Khong phai 14.527 C; giu 11.421 C';self.write(self.envelope(self.prior,utterance=u))
        r=self.review(u,self.prior);self.no_effect(r);self.assertEqual(r['status'],'PROPOSAL_REVIEW')
        self.assertEqual(r['utterance'],u);self.assertEqual(self.prior['preview']['event']['threshold'],11.421)
    def test_duplicate_malformed_size(self):
        for raw in (b'{"schema":1,"schema":2}',b'\xff',b'x'*262145,b'[]'):
            self.file.write_bytes(raw)
            with self.assertRaises((ValueError,UnicodeError)):self.review(prior=self.prior)
    def test_actual_cli_read_only(self):
        self.write(self.envelope(self.prior));out=self.root/'out.json';data=self.root/'data';jobs=self.root/'jobs'
        args=[sys.executable,'-m','ape.research_console_v2','--data-dir',str(data),'--job-dir',str(jobs),'--question',Q,
              '--intent-review-in',str(self.file),'--review-utterance',U,'--result-out',str(out)]
        p=subprocess.run(args,capture_output=True);self.assertEqual(p.returncode,0,p.stderr)
        result=json.loads(out.read_bytes());self.no_effect(result);self.assertEqual(result,self.review(prior=self.prior))
        self.assertEqual({x.name for x in self.root.iterdir()},{'proposal.json','out.json'})
        with patch('ape.research_console_v2.ask_shared',side_effect=AssertionError('unexpected evaluator')) as evaluator:
            for extra in (['--demo-question','q'],['--freeze-ref',''],['--mode','paired'],['--reply','doi nguong thanh 16 C'],['--review-utterance','other'],['--read-only']):
                with self.assertRaises(SystemExit):main(args[3:-2]+extra)
            evaluator.assert_not_called()
        self.assertFalse(jobs.exists());self.assertFalse(data.exists())

if __name__=='__main__':unittest.main()
