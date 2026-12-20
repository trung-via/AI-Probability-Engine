"""A05 supplied-metadata controls; these fixtures do not establish provenance."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ape.data import verify_dataset
from ape.validation import FeatureRevision, Sample, audit_features, chronological_split


def day(value):
    return f"2026-01-{value:02}T00:00:00Z"


class ProvenanceBoundaryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.jsonl"
        self.row = dict(entity="A", event_at=day(1), available_at=day(2),
                        revision_id="v1", value=100)

    def write(self, rows):
        data = "".join(json.dumps(row) + "\n" for row in rows).encode()
        self.path.write_bytes(data)
        return dict(schema_version="0.1", dataset_id="A05-SYNTH",
                    license_status="SYNTHETIC", source="synthetic fixture",
                    timezone="UTC", cutoff=day(3), row_count=len(rows),
                    sha256=hashlib.sha256(data).hexdigest())

    def test_payload_mutation_future_publication_and_normalized_duplicate(self):
        manifest = self.write([self.row])
        self.assertEqual(verify_dataset(manifest, self.path)["rows"], 1)
        self.write([dict(self.row, value=101)])
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            verify_dataset(manifest, self.path)
        cases = (
            ([dict(self.row, available_at=day(4))], "availability"),
            ([self.row, dict(self.row, event_at="2026-01-01T07:00:00+07:00")],
             "duplicate"),
            ([dict(self.row, available_at="2026-01-03T00:00:00")], ""),
            ([dict(self.row, value="100")], "value"),
        )
        for rows, error in cases:
            with self.subTest(rows=rows):
                manifest = self.write(rows)
                with self.assertRaisesRegex(ValueError, error):
                    verify_dataset(manifest, self.path)

    def test_supplied_hash_and_verified_label_prove_neither_value_nor_rights(self):
        manifest = self.write([self.row])
        changed = self.write([dict(self.row, value=999)])
        self.assertNotEqual(changed["sha256"], manifest["sha256"])
        receipt = verify_dataset(dict(changed, license_status="VERIFIED"), self.path)
        self.assertEqual(receipt, dict(sha256=changed["sha256"], rows=1, format="jsonl-r1"))
        with self.assertRaisesRegex(ValueError, "not authorized"):
            verify_dataset(dict(changed, license_status="PENDING"), self.path)

    def test_future_revision_ignored_but_incomplete_catalog_not_detected(self):
        sample = Sample("one", "A", day(4), day(5), day(5))
        old = FeatureRevision("A", "x", day(1), day(2), "v1")
        observed = replace(old, available_at=day(3), revision_id="v2")
        future = replace(old, available_at=day(5), revision_id="v3")
        with self.assertRaisesRegex(ValueError, "stale"):
            audit_features(sample, [old], [old, observed, future])
        with self.assertRaisesRegex(ValueError, "absent"):
            audit_features(sample, [observed], [old, future])
        self.assertEqual(audit_features(sample, [observed], [old, observed, future]),
                         audit_features(sample, [observed], [observed]))
        # A caller omitting a known prior revision changes the auditable claim.
        self.assertEqual(audit_features(sample, [old], [old, future]),
                         audit_features(sample, [old], [old]))

    def test_late_label_at_same_origin_is_purged_across_entities(self):
        rows = [Sample("keep", "A", day(1), day(2), day(2)),
                Sample("leak", "A", day(2), day(3), day(4)),
                Sample("cal_a", "A", day(4), day(5), day(5)),
                Sample("cal_b", "B", "2026-01-04T07:00:00+07:00", day(5), day(5)),
                Sample("test", "A", day(6), day(7), day(7))]
        split = chronological_split(rows, calibration_start=day(4), test_start=day(6))
        self.assertEqual(tuple(r.sample_id for r in split.purged), ("leak",))
        self.assertEqual(tuple(r.sample_id for r in split.calibration), ("cal_a", "cal_b"))
