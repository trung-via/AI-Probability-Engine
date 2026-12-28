import unittest,tempfile
from ape import probability_question_research as r
from pathlib import Path
class ResearchGuard(unittest.TestCase):
    def test_missing_source_no_job(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path);dest=root/'jobs'
            out=r.ask_research('Xac suat nhiet do trung binh De Bilt UTC ngay mai vuot 17.3 C, tai 2023-11-27?',root,dest)
            self.assertEqual(out['status'],'ABSTAIN')
            self.assertIsNone(out['probability'])
            self.assertFalse(dest.exists())
    def test_unsupported_no_job(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path);dest=root/'jobs'
            out=r.ask_research('Xac suat luong mua Bern UTC ngay mai vuot 2 mm, tai 2023-11-27?',root,dest)
            self.assertIsNone(out['probability'])
            self.assertFalse(dest.exists())
    def test_rejected_skips_transfer(self):
        cp={'status':'REJECTED','active_job':None}
        rows=r._stages(cp,{})
        self.assertEqual([x['state'] for x in rows],['SKIPPED']*4)
if __name__=='__main__':unittest.main()
