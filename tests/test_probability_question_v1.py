import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from ape.probability_question_v1 import (
    D,DAY,EVENTS,Q1,Q2,Q3,Q4,Q5,VAR, Event,parse_question,load_power,event_label,
    threshold,freq,freeze,evaluate_question,present_result
)
from ape.research_console_v1 import render,render_summary

def fixture(path,start,end):
    d=D.fromisoformat(start);e=D.fromisoformat(end); vals={}
    while d<=e:
        vals[d.strftime("%Y%m%d")]=3.5 if d.toordinal()%2 else 5.
        d+=DAY
    raw={"geometry":{"coordinates":[106.65,10.75]},"header":{"time_standard":"UTC","sources":["SYN1DEG"],"fill_value":-999.0,"start":start.replace("-",""),"end":end.replace("-",""),"api":{"version":"fixture"}},"parameters":{VAR:{"units":"kW-hr/m^2/day"}},"properties":{"parameter":{VAR:vals}}}
    path.write_text(json.dumps(raw),encoding="utf8")
    return raw
class TestProbabilityQuestion(unittest.TestCase):
    def test_semantics(self):
        d=D(2023,12,1)
        data={d+i*DAY:float(2 if i<0 else (5 if i in (1,4,6,7) else 3)) for i in range(-50,8)}
        self.assertEqual(threshold(EVENTS[Q1],data,d),2.)
        self.assertEqual(event_label(EVENTS[Q1],data,d),1)
        self.assertEqual(event_label(EVENTS[Q2],data,d),0)
        self.assertEqual(event_label(EVENTS[Q3],data,d),1)
        self.assertEqual(event_label(EVENTS[Q4],data,d),1)
        self.assertEqual(event_label(EVENTS[Q5],data,d),0)
        del data[d-8*DAY]
        self.assertIsNone(event_label(EVENTS[Q1],data,d))
        self.assertIsNone(parse_question("Xác suất bức xạ mặt trời ngày mai?")[0])
        self.assertIsNone(parse_question("Xác suất cổ phiếu?")[0])
    def test_availability(self):
        e=Event("daily_above",1,4.,None)
        o=D(2023,12,1)
        self.assertEqual(freq([(o-9*DAY,1),(o-8*DAY,0)],o,e,False),(2/3,1,1,False))
    def test_realistic_fixture_negative_controls(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);train=p/"train.json";held=p/"held.json";frozen=p/"freeze.json"
            fixture(train,"2018-01-01","2021-12-31")
            raw=fixture(held,"2022-01-01","2023-12-08")
            frozen.write_text(json.dumps(freeze(train),ensure_ascii=False),encoding="utf8")
            r=evaluate_question(Q1,train,held,frozen)
            self.assertIn(r["status"],("BASELINE","PREDICT"))
            self.assertLess(abs(r["probability"]-.5),.1) # synthetic near random, not native evidence
            self.assertEqual(r["validation"]["n"],98)
            self.assertEqual(evaluate_question(Q5,train,held,frozen)["status"],"ABSTAIN")
            html=render(train,held,frozen)
            self.assertIn(r["answer_vi"],html)
            self.assertIn("không truy xuất outcome",html)
            del raw["properties"]["parameter"][VAR]["20231123"]
            held.write_text(json.dumps(raw),encoding="utf8")
            self.assertEqual(evaluate_question(Q1,train,held,frozen)["status"],"ABSTAIN")
            raw["header"]["time_standard"]="LST";held.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):load_power(held,"2022-01-01","2023-12-08")
            frozen.write_text("{}")
            with self.assertRaises(ValueError):evaluate_question(Q1,train,held,frozen)
    def test_adverse_candidate_not_promoted(self):
        base={"validation":{"baseline_brier":.23,"model_brier":.25,"predictions":[.6],"baselines":[.5],"labels":[0]}}
        r=present_result(base,.6,30,18,True,(.5,50,25,False))
        self.assertEqual((r["status"],r["probability"],r["model"]),("BASELINE",.5,"empirical"))
        self.assertEqual(r["research_candidate"]["probability"],.6)
        self.assertEqual(r["research_candidate"]["status"],"RETROSPECTIVE_CANDIDATE_NOT_PROMOTED")
        self.assertEqual(r["validation"]["predictions"],[.6])
        self.assertEqual(r["retained_baseline"]["held_brier"],.23)
    def test_summary_schema_escaped(self):
        self.assertIn("UNAVAILABLE",render_summary(None))
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"summary.json";p.write_text(json.dumps({"self_learning_abc":{"text":"<script>bad</script>","receipts":["#13"]}}))
            self.assertIn("&lt;script&gt;bad&lt;/script&gt;",render_summary(p))
            self.assertNotIn("<script>bad</script>",render_summary(p))
            p.write_text('{"unrecognized":{}}')
            with self.assertRaises(ValueError):render_summary(p)
    def test_duplicate_keys_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"raw";p.write_text('{"a":1,"a":2}')
            with self.assertRaises(ValueError):load_power(p,"2018-01-01","2021-12-31")
