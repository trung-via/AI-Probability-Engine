import copy
import unittest
from datetime import datetime, timedelta, timezone
from ape.research_transfer_report_v1 import (
    ARMS, PROVENANCE, freeze_predictions, compare_frozen
)


def pair(i=1, domain="rain", *, p=.25, y=1):
    issue=datetime(2020,1,1,tzinfo=timezone.utc)+timedelta(days=i)
    r=dict(task_id=f"{domain}-{i}",domain=domain,site="site",source_family=f"family-{domain}",
           source_version="v1",source_sha256="a"*64,snapshot_sha256="b"*64,
           dependency_group="group",target_definition="binary",horizon_value=1,
           horizon_unit="day",time_zone="UTC",catalog_support="ELIGIBLE",issue_at=issue.isoformat(),
           label_mature_at=(issue+timedelta(days=2)).isoformat())
    z={**r,"label_raw_sha256":"c"*64,"label_state":"KNOWN","y":y}
    r["arms"]={a:dict(state="ELIGIBLE",p=p,reason="frozen") for a in ARMS}
    return r,z


def set_arm(r,a,p,state="ELIGIBLE"):
    r["arms"][a]=dict(state=state,p=p,reason="explicit status")


def score(*pairs):
    r,z=map(list,zip(*pairs))
    return compare_frozen(r,z,expected_freeze_sha256=freeze_predictions(r))


class TransferTests(unittest.TestCase):
    def test_metrics_references_exact_counts(self):
        r,z=pair()
        set_arm(r,"S0",.9);set_arm(r,"S1",.5);set_arm(r,"S2",.7)
        set_arm(r,"M2",.5);set_arm(r,"M3",.8)
        c=score((r,z))["domains"]["rain"]["comparisons"]
        self.assertEqual(c["S3"]["brier_reference"],.25)
        self.assertEqual(c["S3"]["brier_candidate"],.5625)
        self.assertEqual(c["S3"]["bss"],-1.25)
        self.assertEqual(c["M2"]["reference"],"M0")
        self.assertAlmostEqual(c["M2"]["bss"],1-.25/.5625)
        self.assertEqual(c["M2"]["benefit"],1)
        self.assertEqual(c["S3"]["adverse"],1)
        self.assertEqual(c["M1"]["ties"],1)
        self.assertEqual(c["M1"]["changed"],0)

    def test_exact_roster_freeze_and_provenance(self):
        r,z=pair();h=freeze_predictions([r])
        for bad in ([z,z],[],[{**z,"task_id":"different"}],
                    [{**z,"label_mature_at":"2021-01-01T00:00:00Z"}],
                    [{**z,"source_family":"different"}],[{**z,"y":False}],
                    [{**z,"y":2}],[{**z,"label_raw_sha256":"no"}]):
            with self.assertRaises(ValueError):compare_frozen([r],bad,expected_freeze_sha256=h)
        with self.assertRaises(ValueError):freeze_predictions([r,r])
        set_arm(r,"S2",.2)
        with self.assertRaisesRegex(ValueError,"FREEZE_MISMATCH"):
            compare_frozen([r],[z],expected_freeze_sha256=h)

    def test_invalid_p_and_m0(self):
        r,z=pair()
        for p in (True,math_nan(),float("inf"),-1,1.01,None):
            a=copy.deepcopy(r);set_arm(a,"S2",p)
            with self.assertRaises(ValueError):freeze_predictions([a])
        set_arm(r,"M0",.75)
        with self.assertRaisesRegex(ValueError,"M0_S3_MISMATCH"):freeze_predictions([r])

    def test_unsupported_week_and_noop(self):
        r,z=pair();set_arm(r,"M1",.25,"NO_OP_UNSUPPORTED")
        w,a=pair(domain="weekly");w["horizon_unit"]=a["horizon_unit"]="week"
        for arm in ARMS:set_arm(w,arm,None,"UNSUPPORTED")
        report=score((r,z),(w,a));m=report["equal_domain_macro"]
        self.assertEqual(report["requested"],2);self.assertEqual(m["S3"]["comparable"],1)
        self.assertEqual(m["S3"]["domains"],["rain"])
        self.assertEqual(m["M1"]["comparable"],0);self.assertIsNone(m["M1"]["bss"])
        self.assertEqual(report["domains"]["rain"]["coverage"]["M1"]["NO_OP_UNSUPPORTED"],1)
        set_arm(w,"S0",.25)
        with self.assertRaisesRegex(ValueError,"UNSUPPORTED_NATIVE_HORIZON"):freeze_predictions([w])
        set_arm(r,"M1",.3,"NO_OP_UNSUPPORTED")
        with self.assertRaisesRegex(ValueError,"NOT_A_NO_OP"):freeze_predictions([r])

    def test_common_cohort_and_unknown(self):
        r,z=pair(1);s,t=pair(2);u,v=pair(3)
        set_arm(r,"S2",None,"ABSTAIN")
        set_arm(s,"M2",.25,"NO_OP_UNSUPPORTED")
        v.update(label_state="UNKNOWN",y=None)
        d=score((r,z),(s,t),(u,v))["domains"]["rain"]
        self.assertEqual(d["requested"],3);self.assertEqual(d["known"],2)
        self.assertEqual([d["comparisons"][a]["comparable"] for a in ("S0","S2","S3")],[1]*3)
        self.assertEqual([d["comparisons"][a]["comparable"] for a in ("M2","M3")],[1]*2)
        self.assertEqual(d["comparisons"]["M1"]["comparable"],2)
        self.assertEqual(d["comparisons"]["M2"]["cohort_sha256"],d["comparisons"]["M3"]["cohort_sha256"])

    def test_zero_denominator_macro_and_order(self):
        a,b=pair(1,"a",p=0,y=0);c,d=pair(1,"b",p=.5,y=0);e,f=pair(2,"b",p=.5,y=0)
        set_arm(a,"S2",.5)
        x=score((a,b),(c,d),(e,f));q=x["equal_domain_macro"]["S2"]
        self.assertIsNone(x["domains"]["a"]["comparisons"]["S2"]["bss"])
        self.assertEqual(q["brier_reference"],.125);self.assertEqual(q["brier_candidate"],.25)
        self.assertEqual(q["bss"],-1)
        self.assertEqual(x,score((e,f),(a,b),(c,d)))

    def test_native_scope_and_bound_label(self):
        r,z=pair()
        for k,v in (("issue_at","2020-01-02T07:00:00+07:00"),
                    ("label_mature_at","2020-01-04T07:00:00+07:00"),
                    ("time_zone","Asia/Ho_Chi_Minh"),
                    ("catalog_support","UNSUPPORTED_HORIZON"),
                    ("issue_at","2020-01-02T00:01:00Z")):
            a=copy.deepcopy(r);a[k]=v
            with self.assertRaisesRegex(ValueError,"UNSUPPORTED_NATIVE_SCOPE"):
                freeze_predictions([a])
        a=copy.deepcopy(r);b=copy.deepcopy(z)
        a["time_zone"]=b["time_zone"]="UTC_DATE_PROXY"
        a["catalog_support"]=b["catalog_support"]="ELIGIBLE_DATE_LEVEL_PROXY"
        self.assertEqual(score((a,b))["known"],1)
        a["label_mature_at"]=b["label_mature_at"]="2020-01-04T04:37:11Z"
        self.assertEqual(score((a,b))["known"],1)
        for k,v in (("time_zone","UTC"),("catalog_support","ELIGIBLE")):
            with self.assertRaisesRegex(ValueError,"LABEL_PROVENANCE_MISMATCH"):
                compare_frozen([a],[{**b,k:v}],expected_freeze_sha256=freeze_predictions([a]))

    def test_physical_alias_and_distinct_site_target(self):
        r,z=pair()
        for overrides in ({},{"domain":"renamed"},{"source_version":"revised","source_sha256":"d"*64},
                          {"issue_at":"2020-01-02T07:00:00+07:00"}):
            a={**copy.deepcopy(r),"task_id":"alias",**overrides}
            with self.assertRaisesRegex(ValueError,"DUPLICATE_PHYSICAL_TASK"):
                freeze_predictions([r,a])
        for k,v in (("source_family","other"),("target_definition","other"),("site","other")):
            a={**copy.deepcopy(r),"task_id":"different",k:v}
            self.assertIsInstance(freeze_predictions([r,a]),str)

    def test_ci_reject_mixed_semantic_tasks(self):
        for k,v in (("target_definition","distinct"),("source_version","other"),
                    ("time_zone","UTC_DATE_PROXY"),("source_sha256","f"*64),
                    ("catalog_support","ELIGIBLE_FIXED_PREHELD_DATE_PROXY")):
            pairs=[pair(i) for i in range(8)]
            for r,z in pairs[::2]:
                r[k]=z[k]=v
                if k=="time_zone":r["catalog_support"]=z["catalog_support"]="ELIGIBLE_DATE_LEVEL_PROXY"
            c=score(*pairs)["domains"]["rain"]["comparisons"]["S3"]
            self.assertEqual(c["comparable"],8)
            self.assertIsNone(c["brier_diff_ci95"])

    def test_common_stratum_and_calibration_diagnostics(self):
        r,z=pair(1,p=.25,y=1);s,t=pair(2,p=.75,y=0);u,v=pair(3,p=.9,y=1)
        set_arm(r,"S1",.5);set_arm(s,"S1",.5)
        set_arm(u,"S2",None,"ABSTAIN")
        rep=score((r,z),(s,t),(u,v));d=rep["domains"]["rain"]
        self.assertEqual((rep["positive_count"],rep["negative_count"]),(2,1))
        self.assertEqual((d["positive_count"],d["negative_count"]),(2,1))
        x=d["comparisons"]["S3"]
        self.assertEqual((x["positive_count"],x["negative_count"]),(1,1))
        self.assertEqual(x["positive_brier_reference"],.25)
        self.assertEqual(x["negative_brier_candidate"],.5625)
        self.assertEqual(x["mean_p_candidate"],.5)
        self.assertEqual(x["observed_event_rate"],.5)
        a,b=pair(1,"dry",p=0,y=0)
        m=score((r,z),(a,b))["equal_domain_macro"]["S3"]
        self.assertIsNone(m["positive_brier_reference"])
        self.assertIsNone(m["negative_brier_candidate"])
        self.assertEqual(m["observed_event_rate"],.5)
        single=score((a,b))["domains"]["dry"]["comparisons"]["S3"]
        self.assertIsNone(single["positive_brier_reference"])
        self.assertEqual(single["negative_brier_reference"],0)

    def test_bootstrap_only_contiguous_single_group(self):
        rows=[pair(i) for i in range(8)]
        d=score(*rows)["domains"]["rain"]["comparisons"]["S3"]
        self.assertEqual(d["brier_diff_ci95"],[0,0])
        rows[-1][0]["dependency_group"]=rows[-1][1]["dependency_group"]="other"
        d=score(*rows)["domains"]["rain"]["comparisons"]["S3"]
        self.assertIsNone(d["brier_diff_ci95"])


def math_nan():
    return float("nan")


if __name__=="__main__":
    unittest.main()
