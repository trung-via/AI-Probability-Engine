import unittest
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from ape.core import fingerprint
from ape.versioned_evidence import VersionRecord
from ape.research_evidence_v2 import project_research_evidence
from test_research_evidence_v2 import fixture

def audit_fixture():
    body=fixture()
    body["source_audit"]={"scope":"SYNTHETIC_FIXTURE","rows":[]}
    for i in range(4):
        archive="https://example.org/archive/"+str(i)
        r=VersionRecord(source="fixture audit",series=str(i),site="fixture",event_time="2024-01-01T00:00:00Z",
            valid_time="2024-01-01T00:00:00Z",issued_at=None,published_at=None,
            first_seen_at="2024-01-10T00:00:00Z",revision_id=str(i),supersedes=None,
            content_hash=fingerprint(i),evidence_ref=archive+"#archive-bounded-availability",
            availability_status="UNKNOWN",unit="count",kind="OBSERVATION",value=i)
        cutoff="2024-01-04T00:00:00Z"
        body["versioned"]["records"].append(asdict(r)|{"record_fingerprint":r.fingerprint})
        body["versioned"]["queries"].append({"key":list(r.key),"cutoff":cutoff})
        body["source_audit"]["rows"].append({"source_id":str(i),"record_fingerprint":r.fingerprint,
            "cutoff":cutoff,"content_bytes":5,"source_url":"urn:synthetic:"+str(i),
            "metadata_published_at":"2024-01-02T00:00:00Z",
            "archive_at":"2024-01-03T00:00:00Z" if i<3 else cutoff,
            "archive_url":archive,"archive_index_sha256":sha256(str(i).encode()).hexdigest(),
            "time_precision":"EXACT_TIMESTAMP","limitation":"fixture archive only"})
    return body

class P1600AuditTest(unittest.TestCase):
    def test_archive_strict_modes_separate_and_tie(self):
        body=audit_fixture();r=project_research_evidence(body); a=r["source_audit"]
        self.assertEqual(a["declared_strict_counts"],{"AS_PUBLISHED":0,"AS_OBSERVED":0,"AS_PUBLIC_BY_ARCHIVE_BOUND":3})
        self.assertEqual(a["independently_authenticated_strict_count"],0)
        self.assertEqual(a["rows"][-1]["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]["reason"],"AT_OR_AFTER_CUTOFF")
        self.assertEqual(a["rows"][0]["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]["value"],0)
        self.assertIsNone(a["rows"][0]["decisions"]["AS_PUBLISHED"]["value"])
        self.assertEqual(r["delayed_display"]["views"][-1]["mature_ids"],["P01"])
        self.assertEqual(r["delayed_display"]["views"][-1]["pending"],["P02"])
        self.assertFalse(r["job_created"]); self.assertFalse(r["probability_issued"])
    def test_second_precision_intersecting_cutoff(self):
        obj=audit_fixture();row=obj["source_audit"]["rows"][0]
        row["time_precision"]="SECOND";row["cutoff"]="2024-01-03T00:00:00.500000Z"
        obj["versioned"]["queries"][-4]["cutoff"]=row["cutoff"]
        a=project_research_evidence(obj)["source_audit"]
        self.assertFalse(a["rows"][0]["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]["eligible_declared"])
        row["cutoff"]="2024-01-03T00:00:01Z";obj["versioned"]["queries"][-4]["cutoff"]=row["cutoff"]
        self.assertTrue(project_research_evidence(obj)["source_audit"]["rows"][0]["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]["eligible_declared"])
    def test_historical_archive_replay_locator_binds_capture(self):
        obj=audit_fixture(); obj["source_audit"]["scope"]="HISTORICAL_REVIEW_ONLY"
        for i,row in enumerate(obj["source_audit"]["rows"]):
            row["source_url"]="https://example.org/official/"+str(i)
            stamp="20240103000000" if i<3 else "20240104000000"
            row["archive_url"]="https://web.archive.org/web/"+stamp+"id_/"+row["source_url"]
            row["time_precision"]="SECOND"
            old=obj["versioned"]["records"][i+2]
            r=VersionRecord(**{k:(row["archive_url"]+"#archive-bounded-availability" if k=="evidence_ref" else v)
                               for k,v in old.items() if k!="record_fingerprint"})
            row["record_fingerprint"]=r.fingerprint
            obj["versioned"]["records"][i+2]=asdict(r)|{"record_fingerprint":r.fingerprint}
        self.assertEqual(project_research_evidence(obj)["source_audit"]["declared_strict_counts"]["AS_PUBLIC_BY_ARCHIVE_BOUND"],3)
        # New earlier metadata must not override the exact replay path.
        row=obj["source_audit"]["rows"][3];row["archive_at"]="2024-01-03T00:00:00Z"
        with self.assertRaisesRegex(ValueError,"conflicts with replay locator"):project_research_evidence(obj)
    def test_resealed_bad_audit(self):
        for field,value in (("archive_at","2024-01-11T00:00:00Z"),("archive_at","2024-01-02T00:00:00-00:00"),
            ("archive_url","https://example.org/wrong"),("archive_index_sha256","bad"),
            ("cutoff","2024-01-01T00:00:00Z"),("cutoff","2024-01-04T00:00:00"),
            ("record_fingerprint","f"*64),("source_id","1"),("time_precision","DATE_ONLY"),
            ("content_bytes",True),("metadata_published_at","2030-01-01T00:00:00Z")):
            obj=audit_fixture();obj["source_audit"]["rows"][0][field]=value
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):
                project_research_evidence(obj)
        obj=audit_fixture();obj["source_audit"]["rows"].pop()
        with self.assertRaises(ValueError):project_research_evidence(obj)
    def test_unknown_bytes_and_nonarchive_metadata_never_upgrade(self):
        obj=audit_fixture();row=obj["source_audit"]["rows"][0];row["content_bytes"]=None
        a=project_research_evidence(obj)["source_audit"];self.assertEqual(a["declared_strict_counts"]["AS_PUBLIC_BY_ARCHIVE_BOUND"],2)
        row["archive_at"]=row["archive_url"]=row["archive_index_sha256"]=None
        row["content_bytes"]=5
        a=project_research_evidence(obj)["source_audit"];self.assertEqual(a["rows"][0]["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]["reason"],"ARCHIVE_UNKNOWN")
        self.assertFalse(a["rows"][0]["decisions"]["AS_PUBLISHED"]["eligible_declared"])
if __name__=="__main__":unittest.main()
