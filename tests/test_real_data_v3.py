import copy
from datetime import date, timedelta
import json
import unittest
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ape.core import fingerprint
from ape.data_adapter_v3 import (VERSION, POWER_SERIES, POWER_PRE, POWER_HELD, POWER_PARAMETER,
    CONFIG, ingest, sha, verify_snapshot, visible, week_targets, weekly_observations,
    power_manifest, power_source_url, feature_diagnostics, midnight, stamp, prepare_power,
    reconcile_power)
from ape.walk_forward import dataset, config, issue_forecasts, reconcile_issued

def manifest(raw,parser="json",zone="UTC",mode="ACTUAL_PUBLISHED"):
    return dict(version=VERSION,source_url="fixture:source",license="fixture",license_url="fixture:license",
                timezone=zone,availability_mode=mode,availability_basis="fixture explicit" if mode=="ACTUAL_PUBLISHED" else "assumption",
                retrieved_at="2025-12-01T00:00:00Z",raw_sha256=sha(raw),raw_size=len(raw),parser=parser)

def r(day=1, val=0, rev="r1", pub=None, av=None, series=POWER_SERIES):
    event=f"2024-01-{day:02d}T00:00:00Z"
    pub=pub or event;av=av or pub
    return dict(series_id=series,event_at=event,published_at=pub,available_at=av,revision_id=rev,value=val)

def read(rows,zone="UTC",mode="ACTUAL_PUBLISHED"):
    raw=json.dumps(rows).encode()
    return ingest(raw,manifest(raw,zone=zone,mode=mode))

def loaded_power(span, values=None, coords=[106.7,10.8], time="UTC",units="kW-hr/m^2/day"):
    data={d.strftime("%Y%m%d"):float(2+(d.toordinal()%13)/10)
          for i in range((span[1]-span[0]).days+1) for d in [span[0]+timedelta(days=i)]} if values is None else values
    obj={"header":{"fill_value":-999.,"time_standard":time},"geometry":{"coordinates":coords},
         "parameters":{POWER_PARAMETER:{"units":units}},"properties":{"parameter":{POWER_PARAMETER:data}}}
    raw=json.dumps(obj).encode();return ingest(raw,power_manifest(raw,*span,"2026-12-27T00:00:00Z"))

class RealDataV3Tests(unittest.TestCase):
    def test_raw_size_digest_and_duplicate_json(self):
        raw=b'[{"series_id":"a","series_id":"b"}]'
        with self.assertRaises(ValueError):ingest(raw,manifest(raw))
        raw=b'[]';m=manifest(raw)
        for key,value in (("raw_size",4),("raw_sha256","0"*64)):
            bad={**m,key:value}
            with self.assertRaises(ValueError):ingest(raw,bad)

    def test_csv_zero_null_and_row_width(self):
        header="series_id,event_at,published_at,available_at,revision_id,value\n"
        prefix="x,2024-01-01T00:00:00Z,2024-01-01T00:00:00Z,2024-01-01T00:00:00Z,"
        raw=(header+prefix+"r1,0\n"+"x,2024-01-02T00:00:00Z,,,r2,\n").encode()
        s=ingest(raw,manifest(raw,"csv"));self.assertEqual([x["value"] for x in s["records"]],[0.,None]);self.assertEqual(s["unknown_count"],1)
        for data in [header+prefix+"r1,1,extra\n",header+prefix+"r1\n",header+prefix+"r1,NaN\n"]:
            raw=data.encode()
            with self.assertRaises(ValueError):ingest(raw,manifest(raw,"csv"))

    def test_timing_revision_and_explicit_proxy(self):
        for row in [dict(r(),available_at=None),dict(r(),published_at=None),
                    dict(r(),available_at="2023-12-31T23:59:59Z"),dict(r(),published_at="2024-01-02T00:00:00Z"),
                    dict(r(),available_at="2026-01-01T00:00:00Z")]:
            with self.assertRaises(ValueError):read([row])
        s=read([dict(r(),published_at=None)],mode="RETROSPECTIVE_PROXY")
        self.assertEqual(s["records"][0]["availability_mode"],"RETROSPECTIVE_PROXY")
        self.assertIsNone(s["records"][0]["published_at"])
        with self.assertRaises(ValueError):read([r(),r(rev="r2")])
        with self.assertRaises(ValueError):read([r(),r(av="2024-01-02T00:00:00Z")])

    def test_dst_fold_and_gap(self):
        a=dict(r(),event_at="2024-11-03T01:30:00-04:00",published_at="2024-11-03T06:00:00Z",available_at="2024-11-03T06:00:00Z")
        b=dict(r(),event_at="2024-11-03T01:30:00-05:00",published_at="2024-11-03T07:00:00Z",available_at="2024-11-03T07:00:00Z")
        s=read([a,b],zone="OFFSET_EXPLICIT")
        self.assertNotEqual(s["records"][0]["event_at"],s["records"][1]["event_at"])
        with self.assertRaises(ValueError):read([a],zone="UTC")
        gap=dict(a,event_at="2024-03-10T02:30:00-05:00",published_at="2024-03-10T08:00:00Z",available_at="2024-03-10T08:00:00Z")
        try:ZoneInfo("America/New_York")
        except ZoneInfoNotFoundError:
            with self.assertRaisesRegex(ValueError,"IANA source zone unavailable"):read([a],zone="America/New_York")
        else:
            self.assertEqual(len(read([a,b],zone="America/New_York")["records"]),2)
            with self.assertRaises(ValueError):read([gap],zone="America/New_York")

    def test_revision_unknown_tombstone_and_future_mutation(self):
        a=r(val=2); b=r(val=None,rev="later",pub="2024-01-03T00:00:00Z",av="2024-01-03T00:00:00Z")
        c=r(day=2,val=3)
        s=read([a,b,c])
        selected=visible(s["records"],"2024-01-02T00:00:00Z")
        self.assertEqual([x["value"] for x in selected],[2.,3.])
        selected=visible(s["records"],"2024-01-04T00:00:00Z")
        self.assertEqual([x["value"] for x in selected],[None,3.])
        t=week_targets(date(2024,1,8),date(2024,1,8))[0]
        future=r(day=10,val=8)
        d=feature_diagnostics(s["records"],t)
        self.assertEqual(d,feature_diagnostics(read([a,b,c,future])["records"],t))
        self.assertEqual(d["values"]["last_daily"],3.)
        self.assertFalse(d["used_in_v2_model"])
        self.assertEqual(verify_snapshot(s),s)
        forged=copy.deepcopy(s);forged["records"][0]["source_sha256"]="0"*64
        forged["snapshot_sha256"]=fingerprint({k:v for k,v in forged.items() if k!="snapshot_sha256"})
        with self.assertRaises(ValueError):verify_snapshot(forged)

    def test_week_missing_vs_explicit_zero_and_unknown(self):
        t=week_targets(date(2024,1,1),date(2024,1,1))
        rows=[r(day=i) for i in range(2,9)]
        obs,c=weekly_observations(read(rows)["records"],t,"2024-02-01T00:00:00Z")
        self.assertEqual(obs[0]["label"],0.);self.assertTrue(c[0]["eligible"])
        obs,c=weekly_observations(read(rows[:-1])["records"],t,"2024-02-01T00:00:00Z")
        self.assertEqual(obs,[]);self.assertEqual(c[0]["missing_days"],1)
        rows[-1]["value"]=None
        obs,c=weekly_observations(read(rows)["records"],t,"2024-02-01T00:00:00Z")
        self.assertIsNone(obs[0]["label"]);self.assertEqual(c[0]["explicit_unknown_days"],1)

    def test_power_scope_and_fill(self):
        s=loaded_power(POWER_PRE,{"20180101":-999,"20180102":0})
        self.assertEqual([x["value"] for x in s["records"]],[None,0.])
        self.assertIsNone(s["records"][0]["published_at"])
        self.assertEqual(s["records"][1]["available_at"],"2018-04-03T00:00:00.000000Z")
        for kwargs in [dict(values={"20240101":1}),dict(coords=[106.6,10.8]),dict(time="LST"),dict(units="W/m2"),dict(values={"20180101":-1})]:
            with self.assertRaises(ValueError):loaded_power(POWER_PRE,**kwargs)
        with self.assertRaises(ValueError):prepare_power(loaded_power(POWER_HELD,{}))

    def test_native_v2_fallback_and_delayed_label_small_control(self):
        ts=week_targets(date(2024,1,1),date(2024,2,5))
        obs=[{"target_id":t["target_id"],"revision_id":"x","available_at":t["target_end"],"label":1.}
             for t in ts[:3]]
        ts,revs=dataset(ts,obs)
        c=config({"train_origins":3,"development_origins":2,"expanding":False,"step_origins":1,
                 "recent_sizes":[1],"max_fit_attempts":1,"candidates":["development_recent"]})
        _,issued=issue_forecasts(ts,revs,c,{"source_url":"fixture","license":"fixture","timezone":"UTC","availability_basis":"fixture"})
        self.assertEqual(issued[0]["forecasts"][1]["prediction"]["state"],"BASELINE")
        paired=reconcile_issued(issued,revs,reconciled_at="2024-12-01T00:00:00Z",declared_candidates=c["candidates"])
        self.assertEqual(paired[0]["outcome_status"],"UNKNOWN")
        self.assertEqual(paired,reconcile_issued(issued+issued,revs,reconciled_at="2024-12-01T00:00:00Z",declared_candidates=c["candidates"]))

