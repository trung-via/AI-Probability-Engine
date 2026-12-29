import unittest
from dataclasses import replace, FrozenInstanceError

from ape.versioned_evidence import (
    VersionRecord, VersionStore, AS_PUBLISHED, AS_OBSERVED, LATEST_REVISED,
    canonical_time,
)


def original(**kwargs):
    fields = dict(
        source="agency", series="quantity", site="S1",
        event_time="2024-01-01T00:00:00Z", valid_time="2024-01-01T00:00:00Z",
        issued_at="2024-01-02T08:00:00Z",
        published_at="2024-01-02T08:30:00Z",
        first_seen_at="2024-01-02T08:35:00Z",
        revision_id="v1", supersedes=None,
        content_hash="a"*64, evidence_ref="receipt-1",
        availability_status="VERIFIED", unit="units", kind="OBSERVATION", value=10,
    )
    fields.update(kwargs)
    return VersionRecord(**fields)


def correction(**kwargs):
    fields = dict(
        revision_id="v2", supersedes="v1", content_hash="b"*64,
        evidence_ref="receipt-2", issued_at="2024-01-05T08:00:00Z",
        published_at="2024-01-05T08:30:00Z",
        first_seen_at="2024-01-05T08:35:00Z", value=13,
    )
    fields.update(kwargs)
    return original(**fields)


class VersionTests(unittest.TestCase):
    def test_three_cutoffs(self):
        a,b = original(), correction()
        store=VersionStore([a,b])
        for cutoff,wanted in [
            ("2024-01-02T08:29:59Z",None),
            ("2024-01-03T00:00:00Z",a),
            ("2024-01-05T09:00:00Z",b),
        ]:
            self.assertEqual(store.query(a.key,cutoff,AS_PUBLISHED).record,wanted)
            self.assertEqual(store.query(a.key,cutoff,AS_OBSERVED).record,wanted)
            latest=store.query(a.key,cutoff,LATEST_REVISED)
            self.assertEqual(latest.record,b)
            self.assertFalse(latest.eligible_for_as_of)
            self.assertEqual(latest.reason,"SENSITIVITY_ONLY")

    def test_strict_boundary_equal_is_excluded(self):
        a,b=original(),correction()
        store=VersionStore([a,b])
        self.assertIsNone(store.query(a.key,a.published_at).record)
        self.assertEqual(store.query(a.key,b.published_at).record,a)
        self.assertIsNone(store.query(a.key,a.first_seen_at,AS_OBSERVED).record)
        self.assertEqual(store.query(a.key,b.first_seen_at,AS_OBSERVED).record,a)

    def test_timezone_equivalent_key_and_idempotence(self):
        a=original()
        b=original(event_time="2024-01-01T07:00:00+07:00",valid_time="2023-12-31T19:00:00-05:00")
        store=VersionStore([a])
        self.assertEqual(a,b)
        self.assertFalse(store.append(b))
        q=store.query(("agency","quantity","S1","2024-01-01T07:00:00+07:00",
                       "2024-01-01T07:00:00+07:00"),"2024-01-02T15:31:00+07:00")
        self.assertEqual(q.record,a)
        self.assertEqual(q.availability_basis,"VERIFIED")
        self.assertTrue(q.eligible_for_as_of)

    def test_dst_fold_different_instants(self):
        self.assertEqual(canonical_time("2024-11-03T01:30:00-04:00"),"2024-11-03T05:30:00.000000Z")
        self.assertEqual(canonical_time("2024-11-03T01:30:00-05:00"),"2024-11-03T06:30:00.000000Z")
        for value in ["2024-01-01","2024-01-01T00:00:00","2024-01-01T00:00:00-00:00",
                      "2024-01-01 00:00:00Z","2024-02-30T00:00:00Z","2024-04-31T00:00:00+07:00",
                      "2024-01-01T00:00:00.1234567Z","2024-01-01T00:00:00+00:00:30",
                      "2024-01-01T00:00:00+00:60","2024-01-01T00:00:00+01:99",
                      "2024-01-01T00:00:00+00:99","2024-01-01T00:00:00+24:00",
                      "2024-01-01T00:00:00-00:60"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                canonical_time(value)

    def test_observed_not_inferred_from_today(self):
        a=original(first_seen_at="2026-12-29T16:00:00Z",availability_status="PROXY")
        store=VersionStore([a])
        self.assertIsNone(store.query(a.key,"2024-03-01T00:00:00Z",AS_PUBLISHED).record)
        self.assertIsNone(store.query(a.key,"2024-03-01T00:00:00Z",AS_OBSERVED).record)
        q=store.query(a.key,"2026-12-29T16:00:01Z",AS_OBSERVED)
        self.assertEqual(q.record,a)
        self.assertEqual(q.availability_basis,"OBSERVED_RECEIPT")
        self.assertIsNone(store.query(a.key,"2026-12-29T16:00:01Z",AS_PUBLISHED).record)

    def test_unknown_revision_does_not_backfill(self):
        a=original()
        b=correction(availability_status="UNKNOWN",published_at=None,first_seen_at=None)
        store=VersionStore([a,b])
        self.assertEqual(store.query(a.key,"2024-01-07T00:00:00Z").record,a)
        self.assertEqual(store.query(a.key,"2024-01-07T00:00:00Z",LATEST_REVISED).record,b)

    def test_out_of_order_ingestion_times(self):
        a=original(first_seen_at="2024-01-07T00:00:00Z")
        b=correction()
        store=VersionStore([a,b])
        self.assertEqual(store.query(a.key,"2024-01-06T00:00:00Z",AS_OBSERVED).record,b)
        self.assertEqual(store.query(a.key,"2024-01-08T00:00:00Z",AS_OBSERVED).record,b)

    def test_forecast_future_valid_allowed_only_issued_before_cutoff(self):
        a=original(kind="FORECAST",valid_time="2024-01-07T00:00:00Z")
        store=VersionStore([a])
        self.assertEqual(store.query(a.key,"2024-01-04T00:00:00Z").record,a)
        self.assertIsNone(store.query(a.key,"2024-01-01T12:00:00Z").record)
        with self.assertRaises(ValueError):
            original(kind="FORECAST",issued_at=None)
        with self.assertRaises(ValueError):
            original(kind="FORECAST",issued_at="2024-01-08T00:00:00Z",published_at=None,first_seen_at=None,
                     availability_status="UNKNOWN")

    def test_label_maturity_strict(self):
        a=original(kind="LABEL",label_mature_at="2024-01-04T00:00:00Z",value=1)
        store=VersionStore([a])
        self.assertIsNone(store.query(a.key,"2024-01-03T00:00:00Z").record)
        self.assertIsNone(store.query(a.key,a.label_mature_at,AS_OBSERVED).record)
        self.assertEqual(store.query(a.key,"2024-01-04T00:00:01Z").record,a)
        with self.assertRaises(ValueError):
            original(kind="LABEL")
        with self.assertRaises(ValueError):
            original(kind="LABEL",label_mature_at="2023-12-31T00:00:00Z")

    def test_future_actual_never_backdates(self):
        for kind in ("OBSERVATION","LABEL"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                original(kind=kind,valid_time="2024-01-07T00:00:00Z",
                         label_mature_at="2024-01-08T00:00:00Z" if kind=="LABEL" else None)

    def test_content_id_conflict_and_immutability(self):
        a=original()
        store=VersionStore([a])
        with self.assertRaises(FrozenInstanceError):
            a.value=999
        with self.assertRaises(ValueError):
            store.append(replace(a,value=999))
        self.assertEqual(store.history(a.key),(a,))
        self.assertFalse(store.append(a))
        self.assertTrue(store.append(correction()))
        self.assertFalse(store.append(correction()))
        self.assertEqual(len(store.history(a.key)),2)
        self.assertNotEqual(a.fingerprint,correction().fingerprint)

    def test_lineage_bad_revision(self):
        a,b=original(),correction()
        for bad in [replace(b,supersedes="unknown"),replace(b,site="other"),
                    replace(b,supersedes=None),replace(b,unit="different"),
                    replace(b,kind="LABEL",label_mature_at="2024-01-02T00:00:00Z"),
                    replace(b,published_at=a.published_at,issued_at=a.issued_at),
                    replace(b,published_at="2024-01-02T08:20:00Z",issued_at=a.issued_at)]:
            store=VersionStore([a])
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                store.append(bad)
        store=VersionStore([a,b])
        with self.assertRaises(ValueError):
            store.append(replace(b,revision_id="fork"))
        with self.assertRaises(ValueError):
            VersionStore([b])

    def test_unknown_middle_cannot_hide_reverse_publication(self):
        a=original()
        b=correction(availability_status="UNKNOWN",published_at=None)
        c=correction(revision_id="v3",supersedes="v2",published_at="2024-01-02T08:20:00Z",
                      issued_at="2024-01-02T08:00:00Z")
        store=VersionStore([a,b])
        with self.assertRaises(ValueError):
            store.append(c)

    def test_missing_or_malformed_time_evidence(self):
        cases=[
            {"content_hash":"abc"}, {"evidence_ref":None},
            {"published_at":None}, {"availability_status":"MAYBE"},
            {"first_seen_at":"2024-01-02T08:10:00Z"},
            {"published_at":"2024-01-02T07:00:00Z"},
            {"value":True}, {"value":float("nan")}, {"value":"10"},
            {"source":"  foo"}, {"revision_id":"   "},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                original(**case)

    def test_null_and_no_record_explicit(self):
        a=original(value=None)
        store=VersionStore([a])
        q=store.query(a.key,"2024-01-04T00:00:00Z")
        self.assertIsNone(q.record.value)
        self.assertEqual(q.reason,"MATCH")
        q=store.query(("agency","quantity","other",a.event_time,a.valid_time),"2024-01-04T00:00:00Z")
        self.assertEqual(q.reason,"NO_ELIGIBLE_VERSION")
        self.assertIsNone(q.record)

    def test_prefix_invariance_and_query_pure(self):
        a,b=original(),correction()
        empty=VersionStore()
        earlier="2024-01-01T00:00:00Z"
        before_first=empty.query(a.key,earlier)
        empty.append(a)
        self.assertEqual(empty.query(a.key,earlier),before_first)
        store=VersionStore([a])
        cut="2024-01-03T00:00:00Z"
        before=store.query(a.key,cut)
        store.append(b)
        self.assertEqual(store.query(a.key,cut),before)
        self.assertEqual(store.history(a.key),(a,b))
        with self.assertRaises(ValueError):
            store.query(a.key,cut,"latest")
        with self.assertRaises(ValueError):
            store.query(("agency","quantity","S1"),cut)
        with self.assertRaises(ValueError):
            store.append({"source":"fake"})


if __name__ == "__main__":
    unittest.main()
