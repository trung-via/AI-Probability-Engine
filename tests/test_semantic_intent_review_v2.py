import copy,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from ape import probability_question_v2 as v

Q='Xac suat nhiet do trung binh Bern UTC ngay mai > 11.421 C tai 2023-06-18?'
P={'operation':'SET','canonical_question':Q.replace('11.421','14.527')}

class EvidenceReview(unittest.TestCase):
    def envelope(self,utterance='Doi nguong thanh 14.527 C',proposal=P,prior=None,expected=None,rows=()):
        return {'schema':v.SEMANTIC_REVIEW_V2_SCHEMA,'utterance':utterance,'proposal':dict(proposal),
                'prior_dialogue':prior,'expected_prior_state_id':expected,'field_evidence':list(rows)}
    def check_readonly(self,result):
        self.assertFalse(result['automatic_dispatch']);self.assertFalse(result['semantic_grounding_verified'])
        self.assertFalse(result['active_state_freshness_verified']);self.assertEqual(result['authority'],'UNTRUSTED_MODEL_REVIEW_ONLY')
        for key in ('probability','job','confirmation_id'):self.assertIsNone(result[key])
        self.assertNotIn('preview',result);self.assertNotEqual(result['status'],'READY_TO_CONFIRM')
        self.assertEqual(result['review_sha256'],v.fingerprint({k:x for k,x in result.items() if k!='review_sha256'}))
    def test_bound_and_conflicting_span_display(self):
        prior=v.begin_dialogue(Q);old=copy.deepcopy(prior)
        # Exact span is not proof, including a substring of a larger number or
        # a negated quote. The whole utterance remains visible for review.
        for u in ('Khong phai 14.527 C; giu 11.421 C','Doi nguong thanh 114.527 C','Doi 14.527 C/km'):
            r=v.review_model_intent_v2(self.envelope(u,prior=prior,expected=prior['state_id'],rows=[{'field':'threshold','quote':'14.527 C'}]))
            self.check_readonly(r);self.assertEqual(r['status'],'PROPOSAL_REVIEW');self.assertEqual(r['utterance'],u)
            self.assertEqual(r['field_evidence'][0]['resolution'],'EXACT_SPAN_ONLY');self.assertEqual(r['semantic_review_required_fields'],['threshold'])
            self.assertEqual(r['missing_evidence_fields'],[]);self.assertTrue(r['prior_state_binding_verified'])
        self.assertEqual(prior,old)
    def test_stale_recycled_and_spoof(self):
        prior=v.begin_dialogue(Q);new=v.dialogue_turn(prior,'doi nguong thanh 16 C')
        for state,expected in ((prior,new['state_id']),(new,prior['state_id']),(prior,None),(None,prior['state_id'])):
            r=v.review_model_intent_v2(self.envelope(prior=state,expected=expected))
            self.check_readonly(r);self.assertEqual(r['status'],'BLOCKED_STALE_STATE');self.assertFalse(r['prior_state_binding_verified'])
            self.assertIsNone(r['proposed_event']);self.assertEqual(r['field_deltas'],[])
        forged=copy.deepcopy(prior);forged['preview']['event']['threshold']=14.527
        with self.assertRaises(ValueError):v.review_model_intent_v2(self.envelope(prior=forged,expected=prior['state_id']))
        # Recycled old state plus matching old hash has local consistency only;
        # no live-state freshness can be inferred without an independent caller.
        r=v.review_model_intent_v2(self.envelope(prior=prior,expected=prior['state_id']))
        self.check_readonly(r);self.assertTrue(r['prior_state_binding_verified'])
        with self.assertRaises(ValueError):v.review_model_intent_v2(self.envelope(prior=prior,expected=True))
    def test_strict_prior_body_hash_and_replay_types(self):
        prior=v.begin_dialogue(Q)
        for path,value in ((("preview","event","horizon"),True),(("preview","event","horizon"),1.0),
                           (("field_provenance","horizon","turn"),False),(("field_provenance","horizon","value"),1.0)):
            forged=copy.deepcopy(prior);current=forged
            for key in path[:-1]:current=current[key]
            self.assertEqual(current[path[-1]],value);current[path[-1]]=value
            self.assertNotEqual(v.fingerprint(forged),v.fingerprint(prior))
            # Original claimed state ID, and an attacker-rehashed body/ID.
            with self.assertRaises(ValueError):v.review_model_intent_v2(self.envelope(prior=forged,expected=prior['state_id']))
            forged['state_id']=v.fingerprint({k:x for k,x in forged.items() if k!='state_id'})
            with self.assertRaises(ValueError):v.review_model_intent_v2(self.envelope(prior=forged,expected=forged['state_id']))
        exact=json.loads(json.dumps(prior));r=v.review_model_intent_v2(self.envelope(prior=exact,expected=prior['state_id']))
        self.check_readonly(r);self.assertTrue(r['prior_state_binding_verified'])

    def test_cancellation_evidence_and_blocked_state(self):
        prior=v.begin_dialogue(Q);cancel={'operation':'CANCEL','canonical_question':''}
        u='Khong muon huy cau hoi'
        r=v.review_model_intent_v2(self.envelope(u,proposal=cancel,prior=prior,expected=prior['state_id'],rows=[{'field':'operation','quote':'huy cau hoi'}]))
        self.check_readonly(r);self.assertEqual(r['status'],'CANCEL_REVIEW');self.assertEqual(r['semantic_review_required_fields'],['operation'])
        killed=v.dialogue_turn(prior,'Huy cau hoi');self.assertEqual(killed['status'],'CANCELLED')
        r=v.review_model_intent_v2(self.envelope(prior=killed,expected=killed['state_id']))
        self.check_readonly(r);self.assertEqual(r['status'],'BLOCKED_CANCELLED_STATE');self.assertIsNone(r['proposed_event'])
    def test_offsets_and_duplicate_resolution(self):
        prior=v.begin_dialogue(Q);u='\U0001f327 14.527 C hoac 14.527 C';start=u.index('14.527 C');end=start+len('14.527 C')
        def check(rows):
            r=v.review_model_intent_v2(self.envelope(u,prior=prior,expected=prior['state_id'],rows=rows));self.check_readonly(r);return r
        row={'field':'threshold','quote':'14.527 C'}
        r=check([row]);self.assertEqual(r['field_evidence'][0]['resolution'],'AMBIGUOUS_QUOTE');self.assertEqual(r['unresolved_evidence_fields'],['threshold'])
        r=check([{**row,'start':start,'end':end}]);self.assertEqual(r['field_evidence'][0]['resolution'],'EXACT_SPAN_ONLY')
        r=check([{**row,'start':start+1,'end':end+1}]);self.assertEqual(r['field_evidence'][0]['resolution'],'INVALID_OFFSETS')
        r=check([{**row,'start':True,'end':end}]);self.assertEqual(r['field_evidence'][0]['resolution'],'INVALID_OFFSETS')
        r=check([{**row,'start':start,'end':end},row]);self.assertEqual([x['resolution'] for x in r['field_evidence']],['DUPLICATE_FIELD','DUPLICATE_FIELD'])
        self.assertEqual(r['unresolved_evidence_fields'],['threshold'])
        self.assertEqual(check([{'field':'origin','quote':'14.527 C'}])['extraneous_evidence_fields'],['origin'])
        self.assertEqual(check([])['missing_evidence_fields'],['threshold'])
    def test_actual_cli_and_v1_same_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);i=root/'input.json';o=root/'out.json';jobs=root/'jobs';prior=v.begin_dialogue(Q)
            v1={'utterance':'Doi nguong thanh 14.527 C','proposal':P,'prior_dialogue':prior}
            i.write_text(json.dumps(v1),encoding='utf8')
            args=[sys.executable,'-m','ape.probability_question_v2','--model-intent-review-in',str(i),'--out',str(o)]
            run=subprocess.run(args,capture_output=True);self.assertEqual(run.returncode,0,run.stderr)
            self.assertEqual(json.loads(o.read_bytes()),v.review_model_intent(v1['utterance'],P,prior_dialogue=prior));o.unlink()
            v2=self.envelope(prior=prior,expected=prior['state_id']);i.write_text(json.dumps(v2),encoding='utf8')
            run=subprocess.run(args,capture_output=True);self.assertEqual(run.returncode,0,run.stderr)
            result=json.loads(o.read_bytes());self.assertEqual(result,v.review_model_intent_v2(v2));self.check_readonly(result)
            for extra in (['--job-dir',str(jobs)],['--confirm-dialogue',result['review_sha256']],['--confirm-preview'],['--data-dir',''],['--job-dir',''],['--reply',''],['--clarify-choice',''],['--revised-question',''],['--confirm-dialogue',''],['--dialogue-in',''],['--question','']):
                probe_out=root/'probe-out.json';probe_args=args[:-1]+[str(probe_out)]
                self.assertNotEqual(subprocess.run(probe_args+extra,capture_output=True).returncode,0);self.assertFalse(probe_out.exists())
            with self.assertRaises(ValueError):v.confirm_dialogue(result,result['review_sha256'],temp,jobs)
            with self.assertRaises(ValueError):v.confirm_question(result,temp,jobs)
            self.assertFalse(jobs.exists());self.assertEqual({x.name for x in root.iterdir()},{'input.json','out.json'})
    def test_deterministically_detected_source_role_or_aggregation_requires_clarification(self):
        prefix='Xac suat luong mua De Bilt UTC trong 7 ngay vuot 15 mm '
        canonical='Xac suat tong luong mua De Bilt UTC trong 7 ngay vuot 15 mm tai 2022-01-01?'
        proposal={'operation':'SET','canonical_question':canonical}
        for source,reason in ((prefix+'ke tu 2022-01-01?', 'ORIGIN_OR_FIRST_TARGET_DATE_REQUIRED'),
                              (prefix+'tai 2022-01-01?', 'AGGREGATION_REQUIRED')):
            state=v.begin_dialogue(source)
            self.assertEqual(state['preview']['reason'],reason)
            before=copy.deepcopy(state)
            for prior in (None,state):
                rows=[{'field':'origin','quote':'2022-01-01'}]
                r=v.review_model_intent_v2(self.envelope(source,proposal,prior,prior['state_id'] if prior else None,rows))
                self.check_readonly(r);self.assertEqual((r['status'],r['reason']),('CLARIFY',reason))
                self.assertIsNone(r['proposed_event']);self.assertIsNone(r['target_window'])
                self.assertEqual(r['field_deltas'],[]);self.assertEqual(r['extraneous_evidence_fields'],['origin'])
            self.assertEqual(state,before)
            # Exact numeric parser and legacy review contract remain unchanged.
            self.assertEqual(v.review_model_intent(source,proposal)['status'],'PROPOSAL_REVIEW')
        # User's explicit choices disambiguate the original target window;
        # selecting the initial target day moves the origin back one day.
        source='Xac suat tong luong mua De Bilt UTC trong 7 ngay vuot 15 mm ke tu 2022-01-01?'
        old=v.begin_dialogue(source)
        for reply,origin,first in (('ngay goc','2022-01-01','2022-01-02'),('ngay dau','2021-12-31','2022-01-01')):
            state=v.dialogue_turn(old,reply)
            self.assertEqual(state['status'],'READY_TO_CONFIRM')
            self.assertEqual(state['preview']['event']['origin'],origin)
            self.assertEqual(state['preview']['target_window']['first_inclusive'],first)
            self.assertIsNone(state['job']);self.assertIsNone(state['probability'])
        old=v.begin_dialogue(prefix+'tai 2022-01-01?')
        new=v.dialogue_turn(old,'tong')
        self.assertEqual(new['status'],'READY_TO_CONFIRM');self.assertEqual(new['preview']['event']['aggregation'],'sum')
        self.assertIsNone(new['job']);self.assertIsNone(new['probability'])
        # Explicit canonical source is still review-only; no general language
        # semantics are claimed, no implicit numeric or execution promotion.
        r=v.review_model_intent_v2(self.envelope(canonical,proposal))
        self.check_readonly(r);self.assertEqual(r['status'],'PROPOSAL_REVIEW')
        daily='Xac suat luong mua De Bilt UTC ngay mai tinh tu 2022-01-01 vuot 15 mm?'
        r=v.review_model_intent_v2(self.envelope(daily,{'operation':'SET','canonical_question':daily}))
        self.check_readonly(r);self.assertEqual(r['status'],'PROPOSAL_REVIEW')

    def test_invalid_envelope_and_spoofed_event(self):
        base=self.envelope();
        for bad in ({**base,'proposed_event':{}},{**base,'proposal':{**P,'probability':.8}}, {**base,'expected_prior_state_id':42}, {**base,'field_evidence':[{'field':'threshold','quote':'14.527 C','start':0}]}, {**base,'schema':'APE.SemanticIntentReview.v3'}):
            with self.assertRaises(ValueError):v.review_model_intent_v2(bad)
        no_prior=v.review_model_intent_v2(base);self.check_readonly(no_prior)
        self.assertTrue(no_prior['prior_state_binding_verified']);self.assertIn('origin',no_prior['missing_evidence_fields'])

if __name__=='__main__':unittest.main()
