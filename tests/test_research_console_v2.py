import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from ape.research_console_v2 import ConsoleController, result_text, summary_sections, SECTIONS, CYCLE1

class ConsoleTests(unittest.TestCase):
    def wait_result(self,c):
        until=time.monotonic()+3
        all=[]
        while time.monotonic()<until:
            all+=c.drain()
            if any(k in ("RESULT","ERROR") for k,v in all):return all
            time.sleep(.01)
        self.fail("worker never finished")
    def test_same_question_contract_and_duplicate_inflight(self):
        started=threading.Event();release=threading.Event();calls=[]
        def ask(q,d,j,*,run):
            calls.append((q,d,j,run))
            if run:
                started.set();self.assertTrue(release.wait(2))
                return {"status":"BASELINE","answer_vi":"có bằng chứng","job":{"job_id":"same"}}
            return {"status":"RUNNING","job":{"job_id":"same"}}
        c=ConsoleController("data","jobs",ask)
        self.assertTrue(c.submit("   câu hỏi  "))
        self.assertTrue(started.wait(1))
        self.assertFalse(c.submit("câu hỏi"))
        self.assertTrue(c.read_status())
        release.set()
        rows=self.wait_result(c)
        self.assertEqual([v["job"]["job_id"] for k,v in rows if k=="RESULT"],["same"])
        self.assertEqual([x[0] for x in calls],["câu hỏi","câu hỏi"])
        self.assertEqual(sum(x[-1] for x in calls),1)
        self.assertEqual(calls[0][1:3],(Path("data"),Path("jobs")))
    def test_errors_no_retry(self):
        n=[]
        def bad(*args,**kwargs):
            n.append(1);raise RuntimeError("unknown start")
        c=ConsoleController("a","b",bad);c.submit("q")
        self.assertEqual(self.wait_result(c)[-1][0],"ERROR")
        self.assertEqual(n,[1])
        # After error, only an explicit read-only status check is permitted.
        self.assertTrue(c.read_status())
        until=time.monotonic()+2
        while time.monotonic()<until:
            rows=c.drain()
            if rows:break
            time.sleep(.01)
        self.assertEqual(rows[0][0],"STATUS_ERROR")
        self.assertEqual(n,[1,1])
    def test_readonly_summary_and_no_fake_available(self):
        self.assertEqual(len(SECTIONS),6)
        self.assertIn("8125079027",CYCLE1)
        self.assertTrue(all("UNAVAILABLE" in x for x in summary_sections().values()))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"
            p.write_text(json.dumps({"learning":{"text":"<b>actual?</b>","receipts":["R1"]}}),encoding="utf8")
            self.assertIn("<b>actual?</b>",summary_sections(p)["learning"])
            self.assertIn("không tự xác minh",summary_sections(p)["learning"])
            p.write_text('{"learning":{},"learning":{}}',encoding="utf8")
            with self.assertRaises(ValueError):summary_sections(p)
    def test_receipt_json_rejects_nan(self):
        with self.assertRaises(ValueError):result_text({"probability":float("nan")})
    def test_empty_question(self):
        c=ConsoleController("a","b")
        with self.assertRaises(ValueError):c.submit(" ")

if __name__=="__main__":unittest.main()
