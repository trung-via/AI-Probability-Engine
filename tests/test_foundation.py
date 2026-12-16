import json
import math
import unittest
from tools.check_foundation import ROOT, check, main

class FoundationTests(unittest.TestCase):
    def example(self,k): return json.loads((ROOT/"examples"/f"{k}.json").read_text())
    def test_examples(self): main()
    def invalid(self,k,field,value):
        d=self.example(k);d[field]=value
        with self.assertRaises(ValueError): check(k,d)
    def test_bad_hash(self): self.invalid("dataset","sha256","not hash")
    def test_probability(self): self.invalid("prediction","probability",1.01)
    def test_nan(self): self.invalid("prediction","probability",math.nan)
    def test_bool_probability(self): self.invalid("prediction","probability",True)
    def test_late_issue(self): self.invalid("prediction","issued_at","2026-02-01T00:00:00Z")
    def test_naive_time(self): self.invalid("dataset","cutoff","2026-01-01T00:00:00")
    def test_split_order(self): self.invalid("experiment","test_start","2025-01-01T00:00:00Z")
    def test_trial_zero(self): self.invalid("experiment","trial_budget",0)
    def test_invalid_decision(self): self.invalid("decision","status","WIN")
    def test_unknown_field(self):
        d=self.example("prediction");d["actual"]=1
        with self.assertRaises(ValueError): check("prediction",d)
