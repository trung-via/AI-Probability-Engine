import copy
import json
import unittest
from datetime import datetime,timedelta,timezone

from ape.ape2_benchmark import freeze_predictions, evaluate_frozen, rolling_origin_windows
from ape.core import fingerprint


def utc(t):
    return t.isoformat().replace("+00:00","Z")


def fixture():
    start=datetime(2020,1,1,tzinfo=timezone.utc)
    rows=[];labels=[]
    task={"task_id":"rain_fixture","event_definition":"binary simulated rain event","scope":"SYNTHETIC_FIXTURE",
          "horizon_seconds":86400,"label_policy":"synthetic first observed binary",
          "label_version_policy":"FIRST_OBSERVED","arms":["C","candidate","equal"],"baseline":"C",
          "split_start":utc(start),"split_end":utc(start+timedelta(days=20)),
          "holdout_groups":["new-a","new-b"],"known_ahead_features":["calendar"],
          "block_length":3,"replicates":100,"seed":4567,"epsilon":1e-12}
    for i in range(20):
        o=start+timedelta(days=i)
        for g in ("new-a","new-b"):
            eid=f"{g}:{i}";q=.1+.7*(i%5)/4
            rows.append({"event_id":eid,"entity":g,"source_group":g,"origin":utc(o),
                         "cutoff":utc(o),"target_end":utc(o+timedelta(days=1)),
                         "source_sha":"a"*64,"source_status":"SYNTHETIC","features":[
                            {"name":"calendar","event_time":utc(o+timedelta(days=1)),
                             "available_at":utc(o),"source_sha":"b"*64}],
                         "p":{"C":.3,"candidate":None if i==1 else q,"equal":.45}})
            labels.append({"event_id":eid,"y":int((i%4==0) or (g=="new-b" and i%2==0)),
                           "available_at":utc(o+timedelta(days=2)),"version_sha":"c"*64})
    labels.pop()
    m=freeze_predictions(task,rows,frozen_at="2021-01-01T00:00:00Z")
    return task,rows,labels,m


class Benchmark(unittest.TestCase):
    def test_same_cohort_and_denominators(self):
        t,rows,labels,m=fixture()
        x=evaluate_frozen(m,m["prediction_sha256"],labels,released_at="2021-01-01T00:01:00Z")
        self.assertEqual((x["requested"],x["known_labels"],x["missing_labels"],x["complete_case"],x["known_abstention_any_arm"]),(40,39,1,37,2))
        self.assertEqual(x["arm_coverage"],{"C":40,"candidate":38,"equal":40})
        self.assertEqual(x["source_groups"]["new-a"]["complete_case"],19)
        self.assertEqual(x["source_groups"]["new-b"]["complete_case"],18)
        self.assertEqual(x["comparisons"]["candidate"]["baseline"],x["comparisons"]["equal"]["baseline"])
        self.assertEqual(x["comparisons"]["candidate"]["date_groups"],19)
        self.assertEqual(x["comparisons"]["candidate"]["calendar_gap_days"],1)
        self.assertIsNotNone(x["comparisons"]["candidate"]["brier_ci"])
        self.assertIsNotNone(x["comparisons"]["candidate"]["nll_ci"])
        self.assertFalse(x["formal_gate_advanced"])
        self.assertEqual(evaluate_frozen(m,m["prediction_sha256"],list(reversed(labels)),released_at="2021-01-01T00:01:00Z"),x)
        self.assertEqual(freeze_predictions(t,list(reversed(rows)),frozen_at="2021-01-01T00:00:00Z"),m)
    def test_caller_pin_and_mutation(self):
        t,rows,labels,m=fixture()
        changed=copy.deepcopy(m);changed["rows"][0]["p"]["candidate"]=.99
        with self.assertRaises(ValueError):evaluate_frozen(changed,m["prediction_sha256"],labels,released_at="2021-01-01T00:01:00Z")
        body={k:v for k,v in changed.items() if k!="prediction_sha256"};changed["prediction_sha256"]=fingerprint(body)
        with self.assertRaises(ValueError):evaluate_frozen(changed,m["prediction_sha256"],labels,released_at="2021-01-01T00:01:00Z")
        # Input dictionaries are not aliases of the immutable manifest.
        rows[0]["p"]["candidate"]=.99
        self.assertEqual(m["rows"][0]["p"]["candidate"],.1)
    def test_release_negative_cases(self):
        t,rows,labels,m=fixture()
        for change in (
            [{"event_id":"bad","y":1,"available_at":"2020-02-01T00:00:00Z","version_sha":"c"*64}],
            [labels[0],labels[0]],
            [{**labels[0],"available_at":"2021-01-02T00:00:00Z"}],
            [{**labels[0],"available_at":"2019-01-01T00:00:00Z"}],
            [{**labels[0],"y":True}],
            [{**labels[0],"y":None}],
            [{**labels[0],"version_sha":"z"*64}],
        ):
            with self.subTest(change=change),self.assertRaises(ValueError):
                evaluate_frozen(m,m["prediction_sha256"],change,released_at="2021-01-01T00:01:00Z")
        with self.assertRaises(ValueError):evaluate_frozen(m,m["prediction_sha256"],labels,released_at=m["frozen_at"])
    def test_prediction_negative_cases(self):
        t,rows,labels,m=fixture()
        r=rows[0]
        for change in (
            {**r,"source_group":"training"},
            {**r,"target_end":r["origin"]},
            {**r,"source_status":"VERIFIED"},
            {**r,"source_sha":"z"*64},
            {**r,"cutoff":r["target_end"]},
            {**r,"p":{**r["p"],"C":True}},
            {**r,"p":{**r["p"],"C":float("nan")}},
            {**r,"p":{**r["p"],"new_expert":.4}},
            {**r,"y":1},
            {**r,"features":[{**r["features"][0],"available_at":r["target_end"]}]},
            {**r,"features":[{**r["features"][0],"name":"future_observation"}]},
        ):
            with self.subTest(change=change),self.assertRaises(ValueError):freeze_predictions(t,[change],frozen_at="2021-01-01T00:00:00Z")
        for dup in (r,{**r,"event_id":"different"}):
            with self.assertRaises(ValueError):freeze_predictions(t,[r,dup],frozen_at="2021-01-01T00:00:00Z")
    def test_unknown_and_sparse_groups(self):
        t,rows,labels,m=fixture()
        x=evaluate_frozen(m,m["prediction_sha256"],[],released_at="2021-01-02T00:00:00Z")
        self.assertEqual(x["complete_case"],0);self.assertIsNone(x["comparisons"]["candidate"]["candidate"])
        x=evaluate_frozen(m,m["prediction_sha256"],labels[:1],released_at="2021-01-02T00:00:00Z")
        self.assertEqual(x["comparisons"]["candidate"]["ci_status"],"INSUFFICIENT_DATE_GROUPS")
        self.assertIsNone(x["comparisons"]["candidate"]["brier_ci"])
    def test_rolling_purge_and_holdout(self):
        def r(id,g,o,e,a):
            return dict(event_id=id,source_group=g,origin=o,target_end=e,label_available_at=a)
        metadata=[
            r("early","old","2020-01-01T00:00:00Z","2020-01-02T00:00:00Z","2020-01-02T00:00:00Z"),
            r("equal","old","2020-01-01T00:00:00Z","2020-01-02T00:00:00Z","2020-01-04T00:00:00+00:00"),
            r("later","old","2020-01-03T00:00:00Z","2020-01-04T00:00:00Z","2020-01-05T00:00:00Z"),
            r("not_mature","old","2020-01-01T00:00:00Z","2020-01-02T00:00:00Z",None),
            r("held_old","new","2020-01-01T00:00:00Z","2020-01-02T00:00:00Z","2020-01-02T00:00:00Z"),
            r("test","new","2020-01-04T07:00:00+07:00","2020-01-05T00:00:00Z",None),
            r("test2","new","2020-01-06T00:00:00Z","2020-01-07T00:00:00Z",None)]
        ws=rolling_origin_windows(metadata,["2020-01-04T00:00:00Z","2020-01-06T00:00:00Z"],heldout_groups=["new"],horizon_seconds=86400)
        self.assertEqual(ws[0]["train_ids"],["early"]);self.assertEqual(ws[0]["test_ids"],["test"])
        self.assertEqual(ws[1]["train_ids"],["early","equal","later"]);self.assertEqual(ws[1]["test_ids"],["test2"])
        self.assertEqual(rolling_origin_windows(list(reversed(metadata)),["2020-01-04T00:00:00Z"],heldout_groups=["new"],horizon_seconds=86400)[0],ws[0])


if __name__=="__main__":
    unittest.main()
