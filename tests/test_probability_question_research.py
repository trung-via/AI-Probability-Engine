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
    def test_explicit_freeze_binding(self):
        cp={"status":"WAIT_DATA","checkpoint_sha256":"b"*64,"hypothesis":{"candidate":"seasonal_empirical"}}
        pins=r._freeze_pins(cp,"a"*64)
        good={"url":"https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8151058108",**pins}
        self.assertEqual(r._checked_freeze(good,cp,"a"*64),good)
        for bad in (good["url"],{**good,"job_id":"x"*64},{**good,"checkpoint_sha256":"c"*64},
                    {**good,"hypothesis_sha256":"c"*64},{**good,"url":"https://github.com/other/repo/issues/13#issuecomment-1"}):
            with self.assertRaises(ValueError):r._checked_freeze(bad,cp,"a"*64)
        with self.assertRaises(ValueError):r._checked_freeze(good,{**cp,"status":"COMPLETE"},"a"*64)
    def test_unknown_stage_is_not_failure(self):
        cp={"status":"UNKNOWN","active_job":{"job":{"kind":"G1_BENCHMARK"}}}
        rows=r._stages(cp,{})
        self.assertEqual(rows[0]["state"],"UNAVAILABLE")
        self.assertEqual(rows[0]["reason"],"UNKNOWN_NO_REPLAY")
if __name__=='__main__':unittest.main()
