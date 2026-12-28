import unittest
from ape.sequential_research_memory import seal_experience,choose_model
class SequentialMemoryTest(unittest.TestCase):
    def setUp(self):
        self.ctx={"family":"monthly","features":[.2,.3]}
        self.dev={"E":.2,"S":.19}
        self.rec=seal_experience(dict(event_id="old",family="monthly",context=[.2,.31],source_sha256="a"*64,issue_sha256="b"*64,issued_at="2024-01-01T00:00:00Z",available_at="2024-03-01T00:00:00Z",losses={"E":.1,"S":.9}))
        self.cut="2024-04-01T00:00:00Z"
    def test_eligible_changes_model(self):
        a=choose_model(self.dev,self.ctx,[self.rec],self.cut)
        self.assertEqual(a["chosen_model"],"E");self.assertEqual(len(a["eligible"]),1);self.assertFalse(a["automatic_dispatch"])
        self.assertEqual(choose_model(self.dev,self.ctx,[],self.cut,mode="NO_MEMORY")["chosen_model"],"S")
    def test_equal_cutoff_same_event(self):
        a=choose_model(self.dev,self.ctx,[self.rec],"2024-03-01T00:00:00Z")
        self.assertEqual(a["rejected"],[["old","NOT_AVAILABLE"]])
        self.assertEqual(choose_model(self.dev,self.ctx,[self.rec],self.cut,event_id="old")["rejected"],[["old","SAME_EVENT"]])
    def test_hash_conflict_duplicate(self):
        with self.assertRaises(ValueError):choose_model(self.dev,self.ctx,[{**self.rec,"sha256":"0"*64}],self.cut)
        body={k:v for k,v in self.rec.items() if k!="sha256"};body["losses"]={"E":.9,"S":.1}
        with self.assertRaises(ValueError):choose_model(self.dev,self.ctx,[self.rec,seal_experience(body)],self.cut)
        self.assertEqual(len(choose_model(self.dev,self.ctx,[self.rec,self.rec],self.cut)["eligible"]),1)
    def test_domain_determinism(self):
        a=choose_model(self.dev,{"family":"different","features":[.2,.3]},[self.rec],self.cut)
        self.assertEqual(a["rejected"],[["old","CONTEXT_DOMAIN"]])
        x=choose_model(self.dev,self.ctx,[self.rec],self.cut,mode="SHUFFLED",event_id="x")
        self.assertEqual(x,choose_model(self.dev,self.ctx,[self.rec],self.cut,mode="SHUFFLED",event_id="x"))
