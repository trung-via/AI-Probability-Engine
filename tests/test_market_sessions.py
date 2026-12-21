"""Fabricated session metadata, not a record of any historical trading day."""
import unittest

from ape.core import fingerprint
from ape.market_sessions import ENTITY, RIGHTS_SCOPE, VERSION, map_target
from ape.validation import chronological_split


class MarketSessionTests(unittest.TestCase):
    def setUp(self):
        self.days = [1, 2, 5, 6, 8, 9, 12, 13, 14, 15, 16, 19]
        self.calendar = [{"session": self.day(d), "close_at": self.time(d, 8)} for d in self.days]
        self.observations = [{"session": self.day(d), "available_at": self.time(d, 9),
                              "source_ref": "fabricated"} for d in self.days]

    @staticmethod
    def day(d):
        return f"2099-01-{d:02}"

    @classmethod
    def time(cls, d, h):
        return f"{cls.day(d)}T{h:02}:00:00Z"

    def run_map(self, start=1, horizon=1, cutoff=None, **replacements):
        if cutoff is None:
            cutoff = self.time(start, 10)
        m = {"version": VERSION, "entity": ENTITY, "timezone": "Asia/Ho_Chi_Minh",
             "calendar_version": "fabricated-calendar-v1", "calendar_ref": "fictional-calendar",
             "rights_scope": RIGHTS_SCOPE, "rights_evidence_ref": "fabricated",
             "calendar_sha256": fingerprint(self.calendar),
             "observations_sha256": fingerprint(self.observations), **replacements}
        return map_target(m, self.calendar, self.observations, origin_session=self.day(start),
                          prediction_cutoff=cutoff, horizon=horizon)

    def test_horizons_follow_calendar_not_weekdays_or_row_counts(self):
        result, sample = self.run_map(start=2)
        self.assertEqual(result["target_session"], self.day(5))
        self.assertTrue(sample.label_available_at.startswith(self.time(5, 9)[:-1]))
        self.observations = [x for x in self.observations if x["session"] != self.day(5)]
        result, sample = self.run_map(start=2)
        self.assertEqual((result["target_session"], result["status"], sample),
                         (self.day(5), "TARGET_PUBLICATION_UNKNOWN", None))
        result, sample = self.run_map(start=1, horizon=5)
        self.assertEqual(result["target_session"], self.day(9))
        self.assertEqual(result["missing_interior_publications"], 1)
        self.assertIsNotNone(sample)
        self.assertFalse(result["rights_independently_verified"])
        self.assertEqual(result["g07"], "WAIT")

    def test_asof_and_publication(self):
        result, sample = self.run_map(cutoff=self.time(1, 8))
        self.assertEqual((result["status"], sample), ("ORIGIN_NOT_AVAILABLE_AT_CUTOFF", None))
        result, sample = self.run_map(cutoff=self.time(1, 9))
        self.assertIsNotNone(sample)
        self.observations[0]["available_at"] = None
        self.assertEqual(self.run_map()[0]["status"], "ORIGIN_PUBLICATION_UNKNOWN")
        self.assertEqual(self.run_map(start=19)[0]["status"], "TARGET_OUTSIDE_DECLARED_CALENDAR")
        with self.assertRaises(ValueError):
            self.run_map(cutoff=self.time(2, 10))

    def test_rejects_unsupported_identity_and_bad_metadata(self):
        for overrides in ({"entity": "TOTAL_RETURN_INDEX"}, {"rights_scope": "UNKNOWN"},
                          {"calendar_sha256": "0"*64}, {"observations_sha256": "0"*64}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.run_map(**overrides)
        for h in (True, 7):
            with self.assertRaises(ValueError):
                self.run_map(horizon=h)
        last = self.observations[-1]
        self.observations[-1] = dict(self.observations[0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_map()
        self.observations[-1] = last
        self.calendar[0]["close_at"] = self.time(1, 20)
        with self.assertRaisesRegex(ValueError, "local date"):
            self.run_map()

    def test_existing_split_purges_exact_label_availability_boundary(self):
        self.observations[2]["available_at"] = self.time(5, 10)
        samples = [self.run_map(start=d)[1] for d in (1, 2, 5, 8, 9, 13)]
        split = chronological_split(samples, calibration_start=self.time(5, 10),
                                    test_start=self.time(13, 10))
        self.assertEqual([s.sample_id for s in split.purged], [samples[1].sample_id])

    def test_calendar_must_be_unique_ascending_and_observation_after_close(self):
        self.calendar.reverse()
        with self.assertRaisesRegex(ValueError, "order"):
            self.run_map()
        self.calendar.reverse()
        self.observations[1]["available_at"] = self.time(2, 7)
        with self.assertRaisesRegex(ValueError, "precedes"):
            self.run_map()
