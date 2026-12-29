import itertools
import random
import unittest
from fractions import Fraction

from ape.ape2_diagnostics import corp_brier, threshold_decision, triptych


def exact_fit(probs, labels):
    support=sorted(set(probs));best=None
    for mask in range(1<<(len(support)-1)):
        partitions=[];start=0
        for j in range(len(support)-1):
            if mask&(1<<j):
                partitions.append(support[start:j+1]);start=j+1
        partitions.append(support[start:])
        rates=[]
        for group in partitions:
            ys=[y for p,y in zip(probs,labels) if p in group]
            rates.append(Fraction(sum(ys),len(ys)))
        if rates!=sorted(rates):continue
        pred=[next(r for group,r in zip(partitions,rates) if p in group) for p in probs]
        loss=sum((p-y)**2 for p,y in zip(pred,labels))/len(probs)
        if best is None or loss<best:best=loss
    return best


class Diagnostics(unittest.TestCase):
    def test_exhaustive_tied_support(self):
        # All binary label arrangements on tied 0/.5/1 support.
        ps=[0,0,.5,.5,1,1]
        for ys in itertools.product((0,1),repeat=len(ps)):
            with self.subTest(ys=ys):
                d=triptych(ps,ys,thresholds=[0,.25,.5,.75,1],epsilon=1e-12)
                c=d["corp"]
                self.assertAlmostEqual(c["monotone_fit_brier"],float(exact_fit(ps,ys)),places=14)
                self.assertAlmostEqual(c["raw_brier"],c["miscalibration"]-c["discrimination"]+c["uncertainty"],places=14)
                self.assertAlmostEqual(c["raw_brier"],d["murphy_integral"],places=14)
                self.assertGreaterEqual(c["miscalibration"],0)
                self.assertGreaterEqual(c["discrimination"],0)
                self.assertEqual(sum(p["count"] for p in c["reliability_plateaus"]),len(ps))
                self.assertEqual(sum(p["events"] for p in c["reliability_plateaus"]),sum(ys))
                self.assertEqual(c["reliability_plateaus"],corp_brier(ps[::-1],ys[::-1],epsilon=1e-12)["reliability_plateaus"])
                if 0<sum(ys)<len(ys):
                    wins=sum(1 if p>q else .5 if p==q else 0 for p,y in zip(ps,ys) if y
                             for q,z in zip(ps,ys) if not z)
                    self.assertAlmostEqual(d["roc_auc"],wins/(sum(ys)*(len(ys)-sum(ys))))
                else:
                    self.assertIsNone(d["roc_auc"])
    def test_random_fraction_reference(self):
        rng=random.Random(150008)
        for rep in range(200):
            ps=[rng.randrange(5)/4 for _ in range(12)]
            ys=[rng.randrange(2) for _ in ps]
            d=triptych(ps,ys,thresholds=[.1,.3,.6,.9],epsilon=1e-12)
            self.assertAlmostEqual(d["corp"]["monotone_fit_brier"],float(exact_fit(ps,ys)),places=14)
    def test_explicit_no_alert(self):
        ps=[0,.2,.5,.9,1];ys=[1,0,1,0,1]
        a=threshold_decision(ps,ys,policy="NO_ALERT")
        self.assertEqual((a["TP"],a["FN"],a["FP"],a["TN"]),(0,3,0,2))
        self.assertEqual(a["alerts"],0)
        self.assertIsNone(a["threshold"])
        b=threshold_decision(ps,ys,policy="THRESHOLD",threshold=1)
        self.assertEqual((b["TP"],b["FN"],b["FP"],b["TN"]),(1,2,0,2))
        c=threshold_decision(ps,ys,policy="THRESHOLD",threshold=.5)
        self.assertEqual((c["TP"],c["FN"],c["FP"],c["TN"]),(2,1,1,1))
        self.assertEqual(c["false_alert_rate"],.5)
    def test_invalid_inputs(self):
        for p,y in (([],[]),([.2],[1,0]),([float("nan")],[1]),([True],[1]),([.2],[True]),([1.01],[1])):
            with self.subTest(p=p,y=y),self.assertRaises(ValueError):corp_brier(p,y,epsilon=1e-12)
        for policy,t in (("NO_ALERT",1.1),("THRESHOLD",1.1),("THRESHOLD",None),("THRESHOLD",True),("unknown",None)):
            with self.assertRaises(ValueError):threshold_decision([.5],[1],policy=policy,threshold=t)
        for thresholds in ([],[.5,.4],[.5,.5],[1.1],[True]):
            with self.assertRaises(ValueError):triptych([.5],[1],thresholds=thresholds,epsilon=1e-12)
    def test_no_test_predictions_emitted(self):
        d=corp_brier([.1,.3,.9],[1,0,1],epsilon=1e-12)
        self.assertNotIn("calibrated_predictions",d)
        self.assertEqual(d["use"],"IN_SAMPLE_DIAGNOSTIC_ONLY_NOT_RECALIBRATION")


if __name__=="__main__": unittest.main()
