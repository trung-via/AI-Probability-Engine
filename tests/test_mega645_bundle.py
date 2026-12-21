"""Fabricated shape fixtures only, not actual result records."""
import hashlib
import unittest

from ape.core import canonical_json
from ape.mega645_bundle import PRODUCT, RIGHTS_SCOPE, VERSION, verify_draw_bundle


def fabricated(draw_id, event_day, *, available_day=None, revision=1):
    if available_day is None:
        available_day = event_day
    return {"draw_id": draw_id, "revision": revision, "numbers": [1, 2, 3, 4, 5, 6],
            "event_at": f"2000-01-{event_day:02}T08:00:00Z",
            "available_at": f"2000-01-{available_day:02}T09:00:00Z",
            "source_ref": "fabricated-row"}


class Mega645BundleTests(unittest.TestCase):
    def setUp(self):
        self.inventory = [{"draw_id": "00001", "gap_evidence_ref": None},
                          {"draw_id": "00002", "gap_evidence_ref": "fabricated-gap"},
                          {"draw_id": "00003", "gap_evidence_ref": None}]
        self.rows = [fabricated("00003", 3), fabricated("00001", 1),
                     fabricated("00001", 1, available_day=4, revision=2)]

    def check(self, rows=None, *, reverse_keys=False, **overrides):
        if rows is None:
            rows = self.rows
        raw = "".join(canonical_json(row) + "\n" for row in rows).encode("utf-8")
        manifest = {"version": VERSION, "product": PRODUCT, "rule_version": "fabricated-rule",
                    "cutoff": "2000-01-04T12:00:00Z", "raw_sha256": hashlib.sha256(raw).hexdigest(),
                    "source_ref": "fabricated-source", "rights_scope": RIGHTS_SCOPE,
                    "rights_evidence_ref": "fabricated-rights", "inventory_ref": "fabricated-inventory",
                    "inventory": self.inventory, **overrides}
        if reverse_keys:
            manifest = dict(reversed(tuple(manifest.items())))
            manifest["inventory"] = [dict(reversed(tuple(row.items()))) for row in manifest["inventory"]]
        return verify_draw_bundle(manifest, raw)

    def test_valid_bundle_identical_sets_on_different_draws_and_late_revision(self):
        result = self.check()
        self.assertEqual(result["draw_count"], 2)
        self.assertEqual(result["revision_rows"], 3)
        self.assertEqual(result["documented_gaps"], 1)
        self.assertEqual(result["g06"], "WAIT")
        self.assertTrue(all(result[key] is False for key in ("rights_independently_verified",
            "provenance_independently_verified", "point_in_time_independently_verified", "formal_g06_evaluated")))
        self.assertNotIn("fabricated", str(result))

    def test_receipt_binds_the_manifest_without_echoing_claims(self):
        original = self.check()
        self.assertEqual(original, self.check(reverse_keys=True))
        for overrides in ({"cutoff": "2000-01-04T13:00:00Z"}, {"rule_version": "changed-rule"},
                          {"rights_evidence_ref": "changed-rights"}, {"inventory_ref": "changed-inventory"}):
            with self.subTest(overrides=overrides):
                changed = self.check(**overrides)
                self.assertEqual(original["raw_sha256"], changed["raw_sha256"])
                self.assertNotEqual(original["manifest_sha256"], changed["manifest_sha256"])
                self.assertNotIn(next(iter(overrides.values())), str(changed))
                self.assertFalse(changed["rights_independently_verified"])
        self.assertNotIn("numbers", original)

    def test_exact_json_string_constants(self):
        class NotNative(str):
            pass
        for name, value in (("version", VERSION), ("product", PRODUCT), ("rights_scope", RIGHTS_SCOPE)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.check(**{name: NotNative(value)})

    def test_number_shape(self):
        for bad in ([True, 2, 3, 4, 5, 6], [0, 2, 3, 4, 5, 6],
                    [46, 2, 3, 4, 5, 6], [1, 1, 2, 3, 4, 5], [1, 2, 3, 4, 5]):
            self.rows[0]["numbers"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "six distinct"):
                self.check()

    def test_explicit_scope_not_a_self_grant(self):
        for overrides in ({"rights_scope": "UNKNOWN"}, {"rights_evidence_ref": None},
                          {"rights_scope": "REDISTRIBUTION"}, {"product": "OTHER"},
                          {"raw_sha256": "0" * 64}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.check(**overrides)

    def test_documented_gap_inventory_and_unknown_draws(self):
        for rows in (self.rows[:1], self.rows + [fabricated("00002", 2)],
                     self.rows + [fabricated("00004", 4)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.check(rows)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            self.check(inventory=[self.inventory[0], self.inventory[2]])

    def test_revisions_and_chronology_fail_closed(self):
        for rows in (self.rows + [dict(self.rows[1], numbers=[7, 8, 9, 10, 11, 12])],
                     [*self.rows[:2], dict(self.rows[2], revision=3)],
                     [*self.rows[:2], dict(self.rows[2], available_at=self.rows[1]["available_at"])],
                     [*self.rows[:2], dict(self.rows[2], event_at="2000-01-02T08:00:00Z")],
                     [fabricated("00003", 1), *self.rows[1:]]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.check(rows)

    def test_availability_fail_closed(self):
        for bad in (None, "2000-01-03T09:00:00+00:00",
                    "2000-01-05T09:00:00Z", "2000-01-02T09:00:00Z"):
            self.rows[0]["available_at"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check()
