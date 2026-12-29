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
from ape import evidence_worksheet_v1 as ew

def worksheet():
    q="Xac suat nhiet do trung binh Bern UTC ngay mai > 11.421 C tai 2023-06-18?"
    u="Doi nguong thanh 14.527 C"
    prior=begin_dialogue(q)
    envelope={"schema":SEMANTIC_REVIEW_V2_SCHEMA,"utterance":u,
              "proposal":{"operation":"SET","canonical_question":q.replace("11.421","14.527")},
              "prior_dialogue":prior,"expected_prior_state_id":prior["state_id"],
              "field_evidence":[{"field":"threshold","quote":"14.527 C"}]}
    def row(i,typ,pub,first,relation):
        return {"source_id":"fixture"+str(i),"source_version":"v1","content_sha256":fingerprint(i),
                "evidence_ref":"urn:synthetic:fixture"+str(i),"published_at":pub,"first_seen_at":first,
                "proof_sha256":fingerprint([i,"proof"]) if typ.endswith("DECLARED") else None,
                "time_evidence_type":typ,"relation":relation,"independence_group":"fixture-group"+str(i),
                "support_summary":"fixture summary","limitations":"synthetic, not authentic"}
    return {"schema":ew.SCHEMA,"scope":"SYNTHETIC_OFFLINE","question":u,"event_definition":"Test question definition only",
            "cutoff":"2023-06-18T12:00:00Z","as_of":"2023-06-20T12:00:00Z",
            "base_rate_evidence_limits":"No base rate observed","prior_model_knowledge":"UNKNOWN",
            "review_envelope":envelope,"expected_review_sha256":review_model_intent_v2(envelope)["review_sha256"],
            "sources":[row(1,"PUBLICATION_RECEIPT_DECLARED","2023-06-18T10:00:00Z","2023-06-19T10:00:00Z","SUPPORT"),
                       row(2,"FIRST_SEEN_RECEIPT_DECLARED",None,"2023-06-18T17:00:00+07:00","COUNTER"),
                       row(3,"PROXY","2023-06-17T12:00:00Z",None,"SUPPORT"),
                       row(4,"UNKNOWN",None,None,"NEUTRAL"),
                       row(5,"PUBLICATION_RECEIPT_DECLARED","2023-06-18T19:00:00+07:00",None,"SUPPORT"),
                       row(6,"PUBLICATION_RECEIPT_DECLARED","2023-06-18T12:00:01Z",None,"COUNTER")],
            "proposed_direction":"UNCERTAIN","limitations":"All content synthetic and no probability issued"}

class WorksheetTest(unittest.TestCase):
    def test_chronology_stale_review_and_no_authority(self):
        w=worksheet();r=ew.review_worksheet(w)
        self.assertEqual(r["availability_counts"],{"PRE_CUTOFF_PUBLICATION_DECLARED":1,
            "PRE_CUTOFF_OBSERVED_DECLARED":1,"PROXY":1,"UNKNOWN":1,"AT_CUTOFF_UNORDERED":1,"POST_CUTOFF":1})
        self.assertEqual(r["external_verified_count"],0)
        self.assertEqual(r["declared_pre_cutoff_count"],2)
        self.assertEqual(r["review_status"],"PROPOSAL_REVIEW")
        self.assertIsNone(r["probability"]);self.assertFalse(r["issuance_authorized"])
        self.assertFalse(r["new_job"]);self.assertFalse(r["confirmation_authorized"])
        self.assertEqual(r["declared_support_independence_groups"],["fixture-group1"])
        self.assertEqual(r["declared_counter_independence_groups"],["fixture-group2"])
        w["review_envelope"]["expected_prior_state_id"]="f"*64
        w["expected_review_sha256"]=review_model_intent_v2(w["review_envelope"])["review_sha256"]
        blocked=ew.review_worksheet(w)
        self.assertEqual(blocked["review_status"],"BLOCKED_STALE_STATE")
        self.assertFalse(blocked["confirmation_authorized"])

    def test_resealed_invalid_fields_time_wrong_pins(self):
        mutations=[
            ("time",lambda w:w["sources"][0].update(published_at="2023-07-01T00:00:00Z")),
            ("pin",lambda w:w.update(expected_review_sha256="f"*64)),
            ("p",lambda w:w.update(probability=.8)),
            ("r",lambda w:w["sources"][0].update(probability=.8)),
            ("fake_pit",lambda w:w.update(prior_model_knowledge="KNOWN_PRE_CUTOFF")),
            ("duplicate",lambda w:w["sources"].append(dict(w["sources"][0],content_sha256="e"*64))),
            ("source",lambda w:w["sources"][0].update(evidence_ref="file://foo")),
            ("tz",lambda w:w["sources"][0].update(published_at="2023-06-18T10:00:00")),
            ("unknown_offset",lambda w:w["sources"][0].update(published_at="2023-06-18T10:00:00-00:00")),
            ("future_asof",lambda w:w.update(as_of="2030-01-01T00:00:00Z")),
            ("review_type",lambda w:w.update(review_envelope=[])),
            ("claim",lambda w:w["sources"][0].update(proof_sha256=None)),
        ]
        for name,fn in mutations:
            w=worksheet();fn(w)
            with self.subTest(name=name),self.assertRaises(ValueError):ew.review_worksheet(w)

    def test_local_manifest_cli_parity_same_length_tamper(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);w=root/"worksheet.json";m=root/"manifest.json"
            raw=canonical_json(worksheet()).encode();w.write_bytes(raw)
            manifest=canonical_json({"schema":ew.MANIFEST,"worksheet_sha256":sha256(raw).hexdigest(),
                          "worksheet_bytes":len(raw)}).encode();m.write_bytes(manifest)
            pin=sha256(manifest).hexdigest()
            before={p.name:p.read_bytes() for p in root.iterdir()}
            expected=ew.read_worksheet(m,pin,w)
            out=io.StringIO()
            with redirect_stdout(out):ew.main(["--manifest",str(m),"--pin",pin,"--worksheet",str(w)])
            self.assertEqual(json.loads(out.getvalue()),expected)
            self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})
            w.write_bytes(raw.replace(b"fixture-group1",b"fixture-group9",1))
            with self.assertRaisesRegex(ValueError,"SHA/size"):ew.read_worksheet(m,pin,w)
            with self.assertRaisesRegex(ValueError,"manifest SHA"):ew.read_worksheet(m,"0"*64,w)
