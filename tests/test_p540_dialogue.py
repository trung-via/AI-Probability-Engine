import unittest,tempfile
from pathlib import Path
from ape import probability_question_v2 as v

Q='Xac suat nhiet do trung binh Bern UTC ngay mai vuot 11 C tai 2023-11-11?'
class P540Dialogue(unittest.TestCase):
    def test_compositional_cancel(self):
        for phrase in ('Toi muon huy lenh nay ngay', 'Nho ban bo qua cau hoi do', 'Huy phep tinh hien tai', 'Minh khong muon tiep tuc nua', 'Huy job luon'):
            old=v.begin_dialogue(Q)
            new=v.dialogue_turn(old,phrase)
            self.assertEqual(new['status'],'CANCELLED',phrase)
            self.assertIsNone(new['confirmation_id'])
            self.assertIsNone(new['job']);self.assertIsNone(new['probability'])
            self.assertEqual(v.dialogue_turn(new,'doi nguong thanh 14 C')['status'],'CANCELLED')
            with tempfile.TemporaryDirectory() as path:
                jobs=Path(path)/'jobs'
                with self.assertRaises(ValueError):v.confirm_dialogue(new,old['confirmation_id'],path,jobs)
                self.assertFalse(jobs.exists())
    def test_negative_and_ambiguous(self):
        for phrase in ('Khong huy lenh nay', 'Toi muon dung du bao', 'dung UTC', 'neu huy thi sao', 'Toi muon huy lenh nay neu gio manh', 'doi gia tri nguong sang 15 C va gio manh', 'doi nguong luong mua sang 15 C'):
            new=v.dialogue_turn(v.begin_dialogue(Q),phrase)
            self.assertEqual(new['status'],'NOT_READY',phrase)
            self.assertIsNone(new['confirmation_id'])
    def test_prefixed_stop_vs_reuse(self):
        for phrase in ('Tôi muốn dùng lại câu hỏi này','Hãy dùng lại yêu cầu này','Toi muon dung lai cau hoi nay','Thôi dùng lại'):
            state=v.dialogue_turn(v.begin_dialogue(Q),phrase)
            self.assertNotEqual(state['status'],'CANCELLED',phrase)
            self.assertIsNone(state['job']);self.assertIsNone(state['probability'])
        for phrase in ('Tôi muốn dừng lại câu hỏi này','Hãy dừng lại yêu cầu này'):
            self.assertEqual(v.dialogue_turn(v.begin_dialogue(Q),phrase)['status'],'CANCELLED')
    def test_field_correction_and_stale_token(self):
        old=v.begin_dialogue(Q)
        mid=v.dialogue_turn(old,'Toi muon dieu chinh muc nguong sang 18 C')
        self.assertEqual(mid['status'],'READY_TO_CONFIRM',mid)
        self.assertEqual(mid['preview']['event']['threshold'],18.)
        new=v.dialogue_turn(mid,'Sua ngay tham chieu sang 2023-11-19')
        self.assertEqual(new['status'],'READY_TO_CONFIRM',new)
        self.assertEqual(new['preview']['event']['origin'],'2023-11-19')
        self.assertEqual(new['field_provenance']['threshold']['turn'],1)
        self.assertEqual(new['field_provenance']['origin']['turn'],2)
        with tempfile.TemporaryDirectory() as path:
            jobs=Path(path)/'jobs'
            for token in (old['confirmation_id'],mid['confirmation_id']):
                with self.assertRaises(ValueError):v.confirm_dialogue(new,token,path,jobs)
            self.assertFalse(jobs.exists())
    def test_untrusted_json_only_shadow(self):
        old=v.begin_dialogue(Q);reply='doi nguong thanh 14 C'
        new=v.dialogue_turn(old,reply)
        expected={'status':new['status'],'event':new['preview']['event']}
        good=v.validate_extracted_dialogue_turn(old,reply,expected)
        self.assertEqual(good['status'],'MATCHED');self.assertEqual(good['state'],new)
        for bad in ({**expected,'probability':0.8}, {**expected,'event':{**expected['event'],'threshold':99.}}, {**expected,'event':{**expected['event'],'horizon':True}},None):
            r=v.validate_extracted_dialogue_turn(old,reply,bad)
            self.assertEqual(r['status'],'REJECTED');self.assertEqual(r['state'],new);self.assertIsNone(r['state']['job'])
        cancelled=v.validate_extracted_dialogue_turn(new,'Toi muon huy lenh nay ngay',expected)
        self.assertEqual(cancelled['status'],'REJECTED')
        self.assertEqual(cancelled['state']['status'],'CANCELLED')
        self.assertIsNone(cancelled['state']['confirmation_id'])

if __name__=='__main__':unittest.main()
