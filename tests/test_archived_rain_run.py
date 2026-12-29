import datetime as dt
import json
from decimal import Decimal
import unittest
from ape.archived_rain_run import (
    UTC, ICT, HOUR, RunIdentity, single_run_hourly, ict_week_daily,
    ensemble_week_probability,
)


class ArchivedRunTest(unittest.TestCase):
    def setUp(self):
        init = dt.datetime(2026, 9, 6, tzinfo=UTC)
        self.run = RunIdentity("ecmwf_ifs", init, init + 6*HOUR, "PROXY",
                               init + 16*HOUR, dt.date(2026, 9, 7), (10.72, 106.77))
        self.start = dt.datetime(2026, 9, 7, tzinfo=ICT).astimezone(UTC)

    def test_exact_week_boundaries_and_missing(self):
        rows = {self.start + h*HOUR: Decimal("0.05") for h in range(1,169)}
        rows[self.start] = 500  # preceding hour belongs to Sunday
        rows[self.start + 169*HOUR] = 500
        self.assertEqual(ict_week_daily(self.run, rows), (Decimal("1.20"),)*7)
        rows[self.start + 168*HOUR] = None
        self.assertIsNone(ict_week_daily(self.run, rows))

    def test_member_paths_not_independent_days(self):
        def member(wet):
            return {self.start + h*HOUR: (1 if (h-1)//24 in wet and h%24==0 else 0)
                    for h in range(1,169)}
        members = {"x":(self.run,member({0,1,2})), "y":(self.run,member({3,4}))}
        self.assertEqual(ensemble_week_probability(self.run,members,["x","y"]),.5)
        self.assertIsNone(ensemble_week_probability(self.run,members,["x","y","z"]))
        members["x"][1].pop(self.start+168*HOUR)
        self.assertIsNone(ensemble_week_probability(self.run,members,["x","y"]))
        with self.assertRaises(ValueError):
            ensemble_week_probability(self.run,{"x":members["x"]},["x"])

    def test_run_switch_and_cutoff(self):
        later = RunIdentity("other", self.run.init, self.run.available_at,"PROXY",
                            self.run.cutoff,self.run.monday,self.run.coordinate)
        with self.assertRaises(ValueError):
            ensemble_week_probability(self.run,{"a":(later,{}),"b":(self.run,{})},["a","b"])
        with self.assertRaises(ValueError):
            RunIdentity("model",self.run.init,self.run.cutoff+HOUR,"PROXY",
                        self.run.cutoff,self.run.monday,self.run.coordinate)

    def test_typed_run_and_provider_fields(self):
        from dataclasses import replace
        for fields in ({"model":True},{"model":" "},{"coordinate":(True,False)},{"coordinate":[10.72,106.77]}):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                replace(self.run,**fields)
        with self.assertRaises(ValueError):ensemble_week_probability(self.run,{},"ab")
        raw={"timezone":"GMT","utc_offset_seconds":0,"latitude":10.72,"longitude":106.77,
             "hourly_units":{"time":"iso8601","rain":"mm"},
             "hourly":{"time":["2026-09-06T00:00"],"rain":[None]}}
        for fields in ({"utc_offset_seconds":False},{"latitude":"10.72"},{"longitude":True}):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                single_run_hourly(json.dumps({**raw,**fields}),self.run)

    def test_documented_hourly_parser(self):
        raw={"timezone":"GMT","utc_offset_seconds":0,
             "latitude":10.72,"longitude":106.77,
             "hourly_units":{"time":"iso8601","rain":"mm"},
             "hourly":{"time":["2026-09-06T00:00","2026-09-06T01:00"],"rain":[None,1.2]}}
        rows = single_run_hourly(json.dumps(raw),self.run)
        self.assertEqual(rows[self.run.init+HOUR],Decimal("1.2"))
        for delta in ("2026-09-06T03:00","2026-09-06T00:00"):
            raw["hourly"]["time"][1]=delta
            with self.assertRaises(ValueError): single_run_hourly(json.dumps(raw),self.run)
        raw["hourly"]["time"][1]="2026-09-06T01:00"
        raw["hourly"]["rain"][1]=-1
        with self.assertRaises(ValueError): single_run_hourly(json.dumps(raw),self.run)


if __name__ == "__main__":
    unittest.main()
