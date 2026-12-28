import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ape import historical_ict_rain as rain
from ape import probability_question_v2 as q
from ape import probability_question_research as research

EVENT={"place":rain.PLACE,"variable":"precipitation","aggregation":"count","horizon":7,
       "comparison":">=","threshold":1.0,"upper":None,"count_comparison":">=","count":3,
       "timezone":"ICT","unit":"mm","condition":None,"origin":"2019-05-05"}
SOURCE={"timezone":"ICT","family":rain.FAMILY,"availability_proxy_days":120,
        "coverage":["2014-01-01","2018-12-31"],"revision":"REAL31-pre1-latest-archive",
        "source_url":rain.URL,"license":rain.LICENSE}
class NoQuery(dict):
    def get(self,key,*args):
        if key>=dt.date(2019,5,6):raise AssertionError("query label read")
        return super().get(key,*args)
class RainContract(unittest.TestCase):
    def test_clock_and_missing(self):
        vals=NoQuery()
        for d in range(1,8): vals[dt.date(2014,1,5)+dt.timedelta(days=d)]=1.0 if d<=3 else 0.0
        p=rain.payload(EVENT,vals,SOURCE)
        t=p["targets"][-1];o=p["observations"][-1]
        self.assertEqual((t["origin"],t["target_start"],t["target_end"]),("2019-05-04T17:00:00Z","2019-05-05T17:00:00Z","2019-05-12T17:00:00Z"))
        self.assertEqual(o["label"],None);self.assertEqual(o["available_at"],None)
        self.assertEqual(p["observations"][0]["label"],1)
        self.assertEqual(p["observations"][1]["label"],None)
        vals.pop(dt.date(2014,1,8))
        self.assertIsNone(rain.payload(EVENT,vals,SOURCE)["observations"][0]["label"])
        # Year crossover and 120-day maturity preserved before cutoff.
        self.assertTrue(all(x["available_at"] is None or x["available_at"]<=p["reconciled_at"] for x in p["observations"]))
    def test_scope_reject(self):
        for patch_ in ({"timezone":"UTC"},{"place":"HCMC_STATION"},{"origin":"2019-05-06"},{"origin":"2026-12-27"},{"horizon":6},{"count":2},{"threshold":.99}):
            with self.subTest(patch_):
                with self.assertRaises(ValueError):rain.validate_event({**EVENT,**patch_})
    def test_missing_pack_null_and_no_job(self):
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)/"jobs"
            with patch.object(q,"parse_question",return_value={"status":"PARSED","event":EVENT,"reason":None}):
                result=research.ask_paired("exact ICT grid",d,work,research_selection=True)
            self.assertEqual(result["as_of"],"2019-05-04T17:00:00Z")
            self.assertIsNone(result["probability"])
            self.assertIsNone(result["paired_probability"]["p_candidate"])
            self.assertEqual(result["paired_probability"]["reason"],"SOURCE_UNAVAILABLE_OR_INVALID")
            self.assertFalse(work.exists())
    def test_no_cross_frequency_candidate(self):
        event={**EVENT}
        base={"status":"BASELINE","event":event,"probability":.6,"as_of":"2019-05-04T17:00:00Z","source":{"normalized":{"sha256":"a"*64}},
              "job":{"ledger_path":"fake","receipt_id":"b"*64,"checkpoint":{"checkpoint_sha256":"c"*64}},"answer_vi":"baseline"}
        with patch.object(q,"ask",return_value=base),patch.object(research.supervisor,"read_receipts",return_value={"1":{"receipt_id":"b"*64,"result":{}}}):
            result=research.ask_paired("ICT",None,None,research_selection=True)
        self.assertEqual(result["paired_probability"]["p_baseline"],.6)
        self.assertIsNone(result["paired_probability"]["p_candidate"])
        self.assertEqual(result["paired_probability"]["reason"],"WEEKLY_ICT_CANDIDATE_UNSUPPORTED")
if __name__=="__main__":unittest.main()
