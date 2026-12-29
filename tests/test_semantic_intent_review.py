import json,subprocess,sys,tempfile,unittest
from pathlib import Path
from ape import probability_question_v2 as v
Q='Xac suat nhiet do trung binh Bern UTC ngay mai > 11.421 C tai 2023-06-18?'
class Review(unittest.TestCase):
    def test_proposal_is_not_authority(self):
        r=v.review_model_intent('Ngay goc la 18/06/2023 UTC, nhiet do trung binh Bern ngay tiep theo tren 11.421 C?',{'operation':'SET','canonical_question':Q})
        self.assertEqual(r['status'],'PROPOSAL_REVIEW');self.assertEqual(r['proposed_event']['threshold'],11.421);self.assertFalse(r['semantic_grounding_verified']);self.assertIsNone(r['confirmation_id']);self.assertIsNone(r['probability']);self.assertIsNone(r['job']);self.assertNotIn('preview',r)
        with tempfile.TemporaryDirectory() as tmp:
            jobs=Path(tmp)/'jobs'
            with self.assertRaises(ValueError):v.confirm_dialogue(r,r['review_sha256'],tmp,jobs)
            self.assertFalse(jobs.exists())
    def test_revision_delta_and_cancel(self):
        prior=v.begin_dialogue(Q);p={'operation':'SET','canonical_question':Q.replace('11.421','14.527').replace('2023-06-18','2023-07-16')}
        r=v.review_model_intent('Sua moc va nguong',p,prior_dialogue=prior);self.assertEqual(r['prior_state_id'],prior['state_id']);self.assertEqual({x['field'] for x in r['field_deltas']},{'origin','threshold'});self.assertEqual(prior['preview']['event']['threshold'],11.421)
        c=v.review_model_intent('Dung yeu cau',{'operation':'CANCEL','canonical_question':''},prior_dialogue=prior);self.assertEqual(c['status'],'CANCEL_REVIEW');self.assertEqual(prior['status'],'READY_TO_CONFIRM');self.assertFalse(c['automatic_dispatch'])
        killed=v.dialogue_turn(prior,'Huy yeu cau');b=v.review_model_intent('Sai moc',p,prior_dialogue=killed);self.assertEqual(b['status'],'BLOCKED_CANCELLED_STATE');self.assertIsNone(b['proposed_event']);self.assertIsNone(b['confirmation_id'])
        with self.assertRaises(ValueError):v.review_model_intent('X',p,prior_dialogue={**prior,'state_id':'fake'})
    def test_invalid_and_uncertain(self):
        for x in ({'operation':'SET','canonical_question':Q,'probability':.8},{'operation':'CANCEL','canonical_question':Q},{'operation':True,'canonical_question':''},{'operation':'SET','canonical_question':'   '},{'operation':'CLARIFY','canonical_question':'not empty'}):
            with self.assertRaises(ValueError):v.review_model_intent('Input',x)
        r=v.review_model_intent('Extra condition',{'operation':'SET','canonical_question':Q+' if wind rises'});self.assertEqual(r['status'],'CLARIFY');self.assertIsNone(r['proposed_event']);self.assertFalse(r['automatic_dispatch'])
    def test_actual_cli_review_without_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);i=p/'in.json';o=p/'out.json';i.write_text(json.dumps({'utterance':'hypothetical question','proposal':{'operation':'SET','canonical_question':Q},'prior_dialogue':None}));args=[sys.executable,'-m','ape.probability_question_v2','--model-intent-review-in',str(i),'--out',str(o)];cp=subprocess.run(args,capture_output=True);self.assertEqual(cp.returncode,0,cp.stderr);self.assertEqual(json.loads(o.read_text())['status'],'PROPOSAL_REVIEW');self.assertEqual(set(x.name for x in p.iterdir()),{'in.json','out.json'})
            cp=subprocess.run(args+['--job-dir',str(p/'jobs')],capture_output=True);self.assertNotEqual(cp.returncode,0);self.assertFalse((p/'jobs').exists())
if __name__=='__main__':unittest.main()
