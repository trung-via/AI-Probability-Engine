import unittest
from copy import deepcopy
from ape.core import fingerprint
from ape.delayed_feedback_v1 import DelayedLabelJournal


def t(day):
    return f"2020-01-{day:02}T00:00:00Z"


def pred(pid, day=1, end=2):
    return {"prediction_id": pid, "cutoff": t(day), "target_end": t(end),
            "expert_probabilities": {"E": .7, "M": None}, "issued_probabilities": {"C": .7},
            "effective_weights": {"C":{"E":1.0}}}


def label(pid, value=1, ver="v1", at=3, prior=None):
    return {"prediction_id": pid,"label_version": ver,"value":value,
            "available_at":t(at),"supersedes":prior}


class DelayedTests(unittest.TestCase):
    def test_lifecycle_strict_cutoff_and_out_of_order(self):
        j=DelayedLabelJournal()
        a=j.predict(pred("a"))
        b=j.predict(pred("b",2,3))
        self.assertEqual(j.pending(t(3)),["a","b"])
        self.assertEqual(j.receive(label("b",0,at=3),t(4))["disposition"],"FIRST_OBSERVED")
        self.assertEqual(j.matured(t(4)),[])
        self.assertEqual([r["prediction"]["prediction_id"] for r in j.matured(t(5))],["b"])
        self.assertEqual(j.receive(label("a",at=3),t(6))["disposition"],"FIRST_OBSERVED")
        self.assertEqual([r["prediction"]["prediction_id"] for r in j.matured(t(7))],["b","a"])
        self.assertEqual(j.pending(t(7)),[])
        self.assertEqual(j.matured(t(7))[0]["prediction"],b)
        self.assertEqual(j.matured(t(7))[1]["prediction"],a)

    def test_revision_duplicate_no_update(self):
        j=DelayedLabelJournal(); j.predict(pred("a"))
        j.receive(label("a"),t(4))
        self.assertEqual(j.receive(label("a"),t(5))["disposition"],"DUPLICATE_NO_UPDATE")
        self.assertEqual(j.receive(label("a",0,ver="v2",at=6,prior="v1"),t(7))["disposition"],
                         "REVISION_DIAGNOSTIC_ONLY")
        self.assertEqual(len(j.matured(t(8))),1)
        self.assertEqual(j.matured(t(8))[0]["label"]["value"],1)
        self.assertEqual(j.latest_revisions(t(7))["a"]["label"]["label_version"],"v1")
        self.assertEqual(j.latest_revisions(t(8))["a"]["label"]["value"],0)

    def test_fail_closed_and_transaction(self):
        j=DelayedLabelJournal();j.predict(pred("a"))
        before=j.checkpoint()
        for x,received in [(label("a",at=1),t(2)),(label("a",at=4),t(3)),
                           (label("x"),t(4)),(label("a",ver="v2",prior="v1"),t(4)),
                           (label("a",True),t(4))]:
            with self.assertRaises(ValueError):j.receive(x,received)
            self.assertEqual(j.checkpoint(),before)
        j.receive(label("a"),t(4))
        for x,received in [(label("a",0),t(5)),(label("a",ver="v2",at=3,prior="v1"),t(5)),
                           (label("a",ver="v2",prior="bad"),t(5)),(label("a"),t(3))]:
            with self.assertRaises(ValueError):j.receive(x,received)

    def test_frozen_and_mutation_safe(self):
        j=DelayedLabelJournal()
        p=pred("a"); r=j.predict(p);p["expert_probabilities"]["E"]=0;r["expert_probabilities"]["E"]=0
        x=label("a");j.receive(x,t(4));x["value"]=0
        rows=j.matured(t(5));rows[0]["label"]["value"]=0
        self.assertEqual(j.matured(t(5))[0]["label"]["value"],1)
        self.assertEqual(j.matured(t(5))[0]["prediction"]["expert_probabilities"]["E"],.7)
        with self.assertRaises(ValueError):j.predict(pred("a",5,6))

    def test_restore_recompute_even_resealed(self):
        j=DelayedLabelJournal();j.predict(pred("a"));j.receive(label("a"),t(4))
        cp=j.checkpoint();self.assertEqual(DelayedLabelJournal.restore(cp).checkpoint(),cp)
        for edit in ("hash","wrong_disposition","immature"):
            tam=deepcopy(cp)
            if edit=="hash":tam["events"][1]["label"]["value"]=0
            elif edit=="wrong_disposition":tam["events"][1]["disposition"]="DUPLICATE_NO_UPDATE"
            else:tam["events"][1]["label"]["available_at"]=t(1)
            if edit!="hash":tam["sha256"]=fingerprint({k:v for k,v in tam.items() if k!="sha256"})
            with self.assertRaises(ValueError):DelayedLabelJournal.restore(tam)

    def test_unknown_offset_rejected_across_journal_boundaries(self):
        j=DelayedLabelJournal()
        unknown="2020-01-01T00:00:00-00:00"
        initial=j.checkpoint()
        for field in ("cutoff","target_end"):
            p=pred("a");p[field]=unknown
            with self.assertRaises(ValueError):j.predict(p)
            self.assertEqual(j.checkpoint(),initial)
        for method in (j.matured,j.pending,j.latest_revisions):
            with self.assertRaises(ValueError):method(unknown)
        j.predict(pred("a"))
        known=j.checkpoint()
        bad=label("a");bad["available_at"]="2020-01-03T00:00:00-00:00"
        with self.assertRaises(ValueError):j.receive(bad,t(4))
        with self.assertRaises(ValueError):j.receive(label("a"),"2020-01-04T00:00:00-00:00")
        self.assertEqual(j.checkpoint(),known)
        j.receive(label("a"),"2020-01-04T07:00:00+07:00")
        self.assertEqual(j.matured("2020-01-04T00:00:00+00:00"),[])
        self.assertEqual(j.matured("2020-01-04T19:00:00-05:00")[0]["received_at"],t(4))
        for method in (j.matured,j.pending,j.latest_revisions):
            with self.assertRaises(ValueError):method(unknown)
        # A recomputed outer and inner digest cannot launder an unknown offset.
        cp=j.checkpoint()
        for event_key,stamp_key in (("prediction","cutoff"),("prediction","target_end"),
                                     ("label","available_at"),("receipt","received_at")):
            tam=deepcopy(cp)
            if event_key=="prediction":
                body=tam["events"][0]["prediction"];body[stamp_key]=body[stamp_key].replace("Z","-00:00")
                body["prediction_sha256"]=fingerprint({k:v for k,v in body.items() if k!="prediction_sha256"})
            elif event_key=="label":
                body=tam["events"][1]["label"];body[stamp_key]=body[stamp_key].replace("Z","-00:00")
            else:
                body=tam["events"][1];body[stamp_key]=body[stamp_key].replace("Z","-00:00")
            tam["sha256"]=fingerprint({k:v for k,v in tam.items() if k!="sha256"})
            with self.assertRaises(ValueError):DelayedLabelJournal.restore(tam)

    def test_timezone_and_exact_equality(self):
        j=DelayedLabelJournal();p=pred("a");p["cutoff"]="2020-01-01T07:00:00+07:00"
        self.assertEqual(j.predict(p)["cutoff"],t(1))
        j.receive(label("a"),"2020-01-03T07:00:00+07:00")
        self.assertFalse(j.matured(t(3)))
        self.assertEqual(len(j.matured("2020-01-03T00:00:00.000001Z")),1)
        with self.assertRaises(ValueError):j.matured("2020-01-04T00:00:00")


if __name__=="__main__":
    unittest.main()
