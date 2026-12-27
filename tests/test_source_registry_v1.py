import unittest
from copy import deepcopy
from hashlib import sha256
from ape.source_registry_v1 import seal_source, verify_source, verify_snapshot, registry, classify_recovery

RAW=b"day,value\n2026-01-01,2\n"
def source(raw=RAW, url="https://example.invalid/original", **changes):
    value={"semantics":{"source_family":"fixture","dataset_id":"one","cohort_id":"2026",
                       "target_definition":"daily value","units":"count","timezone":"UTC",
                       "revision_policy":"declared revisions","availability_basis":"synthetic declared observation releases",
                       "frequency":"daily","transformation_id":"identity-v1"},"source_url":url,
           "license":"original deterministic fixture","snapshot_sha256":sha256(raw).hexdigest(),
           "snapshot_bytes":len(raw),"format":"CSV","adapter":"fixture-v1","published_at":None,
           "availability_verification":"RETROSPECTIVE_PROXY","availability_evidence_ref":None,"retention":"ALLOWED"}
    value.update(changes)
    return seal_source(value)

class SourceTests(unittest.TestCase):
    def test_registry_seal_exact_bytes_duplicate_vs_semantic_conflict(self):
        a=source();self.assertEqual(a,verify_source(a))
        self.assertEqual(verify_snapshot(a,RAW)["status"],"BYTES_MATCH_DECLARED_DIGEST")
        with self.assertRaises(ValueError):verify_snapshot(a,b"wrong")
        b=source(url="https://example.invalid/mirror")
        c=source(semantics={**a["semantics"],"units":"other"})
        result=registry([a,b,c,a]);self.assertEqual(result["duplicate_record_count"],1)
        self.assertEqual(len(result["semantic_groups"]),2)
        self.assertEqual(result["same_bytes_conflicting_semantics"],[a["snapshot_sha256"]])
        self.assertFalse(result["independence_verified"])
        bad=deepcopy(a);bad["snapshot_bytes"]=True
        with self.assertRaises(ValueError):verify_source(bad)

    def test_redirect_retry_exact_recovery_requires_actual_bytes(self):
        a=source();b=source(url="https://example.invalid/mirror")
        tr={"attempts":[{"url":a["source_url"],"status":503,"location":None},
          {"url":a["source_url"],"status":302,"location":b["source_url"]},
          {"url":b["source_url"],"status":200,"location":None}],"schema_status":"UNCHANGED"}
        self.assertEqual(classify_recovery(a,b,tr)["status"],"REPORTED_DIGEST_MATCH_BYTES_UNVERIFIED")
        got=classify_recovery(a,b,tr,before_raw=RAW,after_raw=RAW)
        self.assertEqual(got["status"],"EXACT_BYTES_DECLARED_SEMANTICS_MATCH")
        self.assertFalse(got["equivalence_authenticated"]);self.assertFalse(got["network_performed"])
        bad=deepcopy(tr);bad["attempts"][1]["location"]="https://other.invalid/file"
        with self.assertRaises(ValueError):classify_recovery(a,b,bad)
        with self.assertRaises(ValueError):classify_recovery(a,b,tr,before_raw=RAW,after_raw=b"bad")

    def test_schema_revision_rights_and_no_recovery_without_success(self):
        a=source();tr={"attempts":[{"url":a["source_url"],"status":200,"location":None}],"schema_status":"UNCHANGED"}
        self.assertEqual(classify_recovery(a,source(b"new"),tr)["status"],"CANONICAL_EQUIVALENCE_REVIEW_REQUIRED")
        self.assertEqual(classify_recovery(a,a,{**tr,"schema_status":"NORMALIZED"})["status"],"CANONICAL_EQUIVALENCE_REVIEW_REQUIRED")
        self.assertEqual(classify_recovery(a,a,{**tr,"schema_status":"CHANGED"})["status"],"NEW_STUDY_SEMANTICS_CHANGED")
        c=source(semantics={**a["semantics"],"revision_policy":"different"})
        self.assertEqual(classify_recovery(a,c,tr)["status"],"NEW_STUDY_SEMANTICS_CHANGED")
        self.assertEqual(classify_recovery(a,source(retention="PROHIBITED"),tr)["status"],"RETENTION_UNVERIFIED_OR_PROHIBITED")
        for status,expected in [(403,"ACCESS_DENIED_NO_RECOVERY"),(451,"ACCESS_DENIED_NO_RECOVERY"),(503,"NO_SUCCESSFUL_RESPONSE"),(None,"NO_SUCCESSFUL_RESPONSE")]:
            x={"attempts":[{"url":a["source_url"],"status":status,"location":None}],"schema_status":"UNKNOWN"}
            self.assertEqual(classify_recovery(a,a,x)["status"],expected)
        for denial in (401,403,451):
            with self.assertRaises(ValueError):
                classify_recovery(a,a,{"attempts":[{"url":a["source_url"],"status":denial,"location":None},*tr["attempts"]],"schema_status":"UNCHANGED"},before_raw=RAW,after_raw=RAW)

    def test_availability_proxy_not_actual_and_bad_urls(self):
        a=source();b=source(availability_verification="DOCUMENTED_AS_PUBLISHED",availability_evidence_ref="declared release ledger")
        self.assertNotEqual(a["semantic_sha256"],b["semantic_sha256"])
        self.assertEqual(b["evidence_scope"],"DECLARED_METADATA_NOT_AUTHENTICATED")
        for kwargs in ({"availability_verification":"DOCUMENTED_AS_PUBLISHED"},{"availability_verification":"UNKNOWN","availability_evidence_ref":"bogus"},{"license":"UNKNOWN"},{"url":"https://u:p@example.invalid/data"},{"url":"http://example.invalid/data"}):
            with self.assertRaises(ValueError):source(**kwargs)

if __name__=="__main__":unittest.main()
