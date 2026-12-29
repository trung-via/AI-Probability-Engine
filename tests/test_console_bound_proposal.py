import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ape import probability_question_v2 as q
from ape import research_console_v2 as c
from ape.core import fingerprint

Q = 'Xac suat nhiet do trung binh Bern UTC ngay mai > 9.143 C tai 2023-05-19?'
U = 'Khoan, thay 9.143 C bang 13.537 C nhe'
CANON = Q.replace('9.143', '13.537')


class ConsoleBoundProposal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.data=self.root/'uncreated-data';self.jobs=self.root/'uncreated-jobs'
        self.prior=q.begin_dialogue(Q)
        self.request=c.build_console_intent_request(utterance=U,dialogue=self.prior)
        self.path=self.root/'response.json'

    def response(self, request=None, operation='SET', text=CANON, evidence=None):
        return {'schema':c.MODEL_RESPONSE_SCHEMA,'request_sha256':(request or self.request)['request_sha256'],
                'proposal':{'operation':operation,'canonical_question':text},
                'field_evidence':evidence if evidence is not None else [{'field':'threshold','quote':'13.537 C'}]}

    def review(self,res,*,utterance=U,prior=None):
        self.path.write_text(json.dumps(res),encoding='utf-8')
        return c.review_console_proposal(self.path,utterance=utterance,dialogue=self.prior if prior is None else prior)

    def test_export_minimal_and_exact(self):
        self.assertEqual(self.request['request_sha256'],fingerprint({k:v for k,v in self.request.items() if k!='request_sha256'}))
        self.assertEqual(set(self.request['prior']),{'state_id','status','question','event','target_window'})
        self.assertEqual(self.request['prior']['state_id'],self.prior['state_id'])
        serialized=json.dumps(self.request)
        self.assertNotIn(self.prior['confirmation_id'],serialized)
        self.assertNotIn('confirmation_id',serialized)
        for u in ('',' ',None,'x'*1201):
            with self.assertRaises(ValueError):c.build_console_intent_request(utterance=u,dialogue=self.prior)
        tamper=copy.deepcopy(self.prior);tamper['preview']['event']['horizon']=True
        with self.assertRaises(ValueError):c.build_console_intent_request(utterance=U,dialogue=tamper)
        self.assertNotEqual(self.request['request_sha256'],c.build_console_intent_request(utterance=U+' ',dialogue=self.prior)['request_sha256'])

    def test_exact_response_no_state_or_execution_authority(self):
        before=copy.deepcopy(self.prior)
        with patch.object(q,'ask',side_effect=AssertionError('unexpected evaluator')) as evaluator:
            response=self.review(self.response())
            evaluator.assert_not_called()
        self.assertEqual(response['status'],'PROPOSAL_REVIEW')
        self.assertFalse(response['semantic_grounding_verified'])
        self.assertFalse(response['automatic_dispatch'])
        self.assertIsNone(response['confirmation_id']);self.assertIsNone(response['probability']);self.assertIsNone(response['job'])
        self.assertEqual(response['proposed_event']['threshold'],13.537)
        self.assertEqual(self.prior,before)
        display=c.proposal_review_text(response)
        self.assertIn('not applied',display);self.assertIn(CANON,display);self.assertIn('13.537 C',display)
        self.assertIn('Literal quotes do not verify meaning',display)
        revised=q.dialogue_turn(self.prior,CANON)
        self.assertEqual(revised['status'],'READY_TO_CONFIRM')
        with patch.object(q,'confirm_question',side_effect=AssertionError('must reject stale token')) as conf:
            with self.assertRaises(ValueError):q.confirm_dialogue(revised,self.prior['confirmation_id'],self.data,self.jobs)
            conf.assert_not_called()

    def test_stale_and_malformed_binding(self):
        revised=q.dialogue_turn(self.prior,CANON)
        for response,utterance,prior in ((self.response(),U+' ',self.prior),(self.response(),U,revised),
                ({**self.response(),'request_sha256':'0'*64},U,self.prior),
                ({**self.response(),'confirmation_id':'fake'},U,self.prior),
                ({**self.response(),'prior_dialogue':self.prior},U,self.prior)):
            with self.assertRaises(ValueError):self.review(response,utterance=utterance,prior=prior)
        self.assertFalse(self.jobs.exists());self.assertFalse(self.data.exists())

    def test_cancellation_and_ambiguous_evidence_remain_advisory(self):
        user='Thoi, huy cau hoi nay'
        request=c.build_console_intent_request(utterance=user,dialogue=self.prior)
        response=self.review(self.response(request,operation='CANCEL',text='',evidence=[{'field':'operation','quote':'huy cau hoi'}]),utterance=user)
        self.assertEqual(response['status'],'CANCEL_REVIEW');self.assertEqual(self.prior['status'],'READY_TO_CONFIRM')
        killed=q.dialogue_turn(self.prior,'Huy cau hoi')
        self.assertEqual(killed['status'],'CANCELLED')
        request=c.build_console_intent_request(utterance=U,dialogue=killed)
        blocked=self.review(self.response(request),prior=killed)
        self.assertEqual(blocked['status'],'BLOCKED_CANCELLED_STATE');self.assertIsNone(blocked['proposed_event'])
        wrong='Khong doi thanh 13.537 C'
        request=c.build_console_intent_request(utterance=wrong,dialogue=self.prior)
        proposal=self.review(self.response(request),utterance=wrong)
        self.assertFalse(proposal['semantic_grounding_verified']);self.assertIsNone(proposal['confirmation_id'])

    def test_actual_cli_file_pair_and_preview(self):
        start=['--data-dir',str(self.data),'--job-dir',str(self.jobs),'--question',Q]
        export=self.root/'request.json';result=self.root/'review.json';prev=self.root/'preview.json'
        def run(args):return subprocess.run([sys.executable,'-m','ape.research_console_v2',*start,*args],capture_output=True)
        ret=run(['--intent-request-out',str(export),'--review-utterance',U]);self.assertEqual(ret.returncode,0,ret.stderr)
        self.assertEqual(json.loads(export.read_bytes()),self.request)
        second=run(['--intent-request-out',str(export),'--review-utterance','other']);self.assertNotEqual(second.returncode,0)
        self.assertEqual(json.loads(export.read_bytes()),self.request)
        self.path.write_text(json.dumps(self.response()),encoding='utf-8')
        ret=run(['--intent-review-in',str(self.path),'--review-utterance',U,'--result-out',str(result)]);self.assertEqual(ret.returncode,0,ret.stderr)
        self.assertEqual(json.loads(result.read_bytes()),self.review(self.response()))
        ret=run(['--dialogue-preview-only','--reply',CANON,'--result-out',str(prev)]);self.assertEqual(ret.returncode,0,ret.stderr)
        self.assertEqual(json.loads(prev.read_bytes()),q.dialogue_turn(self.prior,CANON))
        with patch.object(c,'ask_shared',side_effect=AssertionError('unexpected evaluator')) as evaluator:
            for extra in (['--mode','paired'],['--read-only'],['--demo-question','x'],['--freeze-ref','{}'],['--intent-request-out',str(self.root/'bad')]):
                with self.assertRaises(SystemExit):c.main(start+['--dialogue-preview-only',*extra])
            evaluator.assert_not_called()
        self.assertFalse(self.jobs.exists());self.assertFalse(self.data.exists())


if __name__=='__main__':unittest.main()
