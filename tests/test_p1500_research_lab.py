from copy import deepcopy
import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path

from ape.core import fingerprint, canonical_json
from ape.probability_question_v2 import begin_dialogue, review_model_intent_v2, SEMANTIC_REVIEW_V2_SCHEMA
from tools import p1500_research_lab as lab


def separate_fixture():
    # Deliberately unrelated hand-constructed data; never consume study seed.
    return [{"origin":i*2,"available":i*2,"mature":i*2+1,
             "x":list(lab.GRID[i%16]),"y":int(i%7==0 or (i%13==0 and i%3==0))}
            for i in range(576)]

class BoundedResearchTest(unittest.TestCase):
    def test_budget_same_initial_pool_and_invariance(self):
        r=separate_fixture()
        f=lab.prepare(0,"null",r[:192],r[192:320])
        arms={a["method"]:a for a in f["arms"]}
        self.assertEqual([len(arms[a]["trials"]) for a in lab.ARMS],[4,4,24,24])
        self.assertEqual([x["expression"] for x in arms["random"]["trials"][:6]],
                         [x["expression"] for x in arms["evolution"]["trials"][:6]])
        self.assertEqual(f,lab.prepare(0,"null",r[:192],r[192:320]))
        before=fingerprint(f)
        original=lab.score(f,r[320:])
        mutated=lab.score(f,[{**x,"y":1-x["y"]} for x in r[320:]])
        self.assertNotEqual(original,mutated)
        self.assertEqual(before,fingerprint(f))
        self.assertTrue(all(0<=p<=1 for a in f["arms"] for p in a["probabilities"]))
        invalid=deepcopy(f);invalid["C"][0]=.99
        with self.assertRaisesRegex(ValueError,"tampered"):lab.score(invalid,r[320:])

    def test_leakage_wrong_origin_split_feature_and_late_available(self):
        r=separate_fixture(); train=r[:192];val=r[192:320]
        bads=[]
        for key,v in (("available",999),("mature",0),("origin",2),("x",[1,1,1,1,1]),("y",True),("future_label",1)):
            c=deepcopy(train);c[0][key]=v;bads.append(c)
        for x in bads:
            with self.subTest(x=x[0]),self.assertRaises(ValueError):lab.prepare(0,"null",x,val)
        with self.assertRaises(ValueError):lab.prepare(0,"null",train,r[320:448])

    def test_safe_formula_and_bounds(self):
        r=separate_fixture()[:192]; c=lab.bins(r); base,_=lab.baseline(r)
        valid=lab.formula_fit(["mul",["var","x0"],["var","x1"]],c,base)
        self.assertEqual(valid["nodes"],3)
        self.assertTrue(abs(valid["coefficient"])<=.3)
        for expr in (["call","os"],["var","x4"],["const",True],["const",5],["div",["const",1],["const",1]],["neg",["neg",["neg",["neg",["var","x0"]]]]],["var",[]],["mul",["const",1],["const",1]]):
            with self.subTest(expr=expr),self.assertRaises(ValueError):lab.formula_fit(expr,c,base)

    def test_hypothesis_group_preselect_only(self):
        r=separate_fixture();f=lab.prepare(0,"planted",r[:192],r[192:320])
        arms={a["method"]:a for a in f["arms"]}
        self.assertEqual(arms["fixed"]["hypothesis_diagnostic"],arms["adaptive"]["hypothesis_diagnostic"])
        group=arms["adaptive"]["chosen_hypothesis"]
        self.assertEqual([x["expression"] for x in arms["adaptive"]["trials"]],lab.hypotheses()[group])
        self.assertEqual(sum(x["status"] in ("DUPLICATE","REJECTED","VALID") for x in arms["random"]["trials"]),24)

    def test_fixed_protocol_mismatch_has_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); protocol=d/"protocol.json"; protocol.write_text("{}",encoding="utf8")
            destination=d/"result"
            with self.assertRaisesRegex(ValueError,"protocol digest mismatch"):
                lab.run(destination,protocol)
            self.assertFalse(destination.exists())
