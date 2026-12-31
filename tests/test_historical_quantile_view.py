"""Opt-in historical quantile view: synthetic controls, no actual outcome inputs."""
import copy
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256, sha1
from pathlib import Path
from unittest.mock import patch, MagicMock

from ape import research_evidence_v2 as ev
from ape.research_console_v2 import main, historical_bundle_text, historical_bundle_gui

LEVELS = [".01",".025",".05",".10",".15",".20",".25",".30",".35",".40",".45",
          ".50",".55",".60",".65",".70",".75",".80",".85",".90",".95",".975",".99"]
HEADER = ["forecast_date","target","target_end_date","location","type","quantile","value"]

def rows(values=None):
    values = list(range(90,113)) if values is None else values
    return [["2022-09-05","2 wk ahead inc death","2022-09-17","PL","quantile",q,str(v)]
            for q,v in zip(LEVELS,values)]

def raw(rows_):
    f = io.StringIO(newline="")
    w = csv.writer(f); w.writerow(HEADER); w.writerows(rows_)
    return f.getvalue().encode()

def body(b):
    commit="a"*40
    return {"schema": ev.QUANTILE_VIEW_SCHEMA,"scope":"HISTORICAL_RESEARCH_ONLY",
            "as_of":"2024-01-01T00:00:00Z",
            "source":{"provider":"European COVID-19 Forecast Hub",
                      "archive":"european-modelling-hubs/covid19-forecast-hub-europe_archive",
                      "model":"EuroCOVIDhub-ensemble","license":"CC-BY-4.0","commit":commit,
                      "git_blob":sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest(),
                      "raw_sha256":sha256(b).hexdigest(),"raw_bytes":len(b),
                      "source_url":"https://raw.githubusercontent.com/european-modelling-hubs/covid19-forecast-hub-europe_archive/"+commit+"/data-processed/EuroCOVIDhub-ensemble/2022-09-05-EuroCOVIDhub-ensemble.csv",
                      "selected_commit_author_at":"2022-09-07T11:58:16Z",
                      "selected_commit_committed_at":"2022-09-07T11:58:16Z",
                      "observed_receipt_at":"2023-12-01T00:00:00Z",
                      "availability_basis":"ARCHIVE_COMMIT_TIME_PROXY","evidence_ref_sha256":"b"*64},
            "case":{"origin":"2022-09-05","country":"PL","target":"2 wk ahead inc death",
                    "target_start":"2022-09-11","target_end":"2022-09-17","horizon":2,
                    "unit":"reported_weekly_deaths_count"},
            "query":{"comparator":"GT","threshold":100,"cutoff":"2022-09-08T00:00:00Z"}}

class QuantileViewTests(unittest.TestCase):
    def project(self, r):
        b=raw(r);return ev.project_historical_quantile_view(body(b),b)

    def test_atomic_grid_and_ties(self):
        r=self.project(rows())
        self.assertEqual(len(r["quantiles"]),23)
        # q(.45)=100, q(.50)=101; equality belongs to <= side.
        self.assertEqual(r["probability_bracket"],{"lower":"0.50","lower_inclusive":False,
                         "upper":"0.55","upper_inclusive":True,"exact_probability":None})
        self.assertIsNone(r["probability"]);self.assertFalse(r["job_created"])
        self.assertFalse(r["probability_issued"]);self.assertFalse(r["eligible_for_strict_pit"])
        self.assertEqual(r["availability_status"],"PROXY")
        self.assertEqual(r["source_authentication"],"CALLER_DECLARED_NOT_AUTHENTICATED")

    def test_grid_extremes_and_missing(self):
        low=self.project(rows([100]*23))["probability_bracket"]
        high=self.project(rows([101]*23))["probability_bracket"]
        self.assertEqual((low["lower"],low["lower_inclusive"],low["upper"]),( "0",True,"0.01"))
        self.assertEqual((high["lower"],high["lower_inclusive"],high["upper"]),( "0.99",False,"1"))
        other=rows();[z.__setitem__(3,"CZ") for z in other]
        result=self.project(other)
        self.assertEqual(result["status"],"UNKNOWN_CASE_NOT_FOUND")
        self.assertIsNone(result["quantiles"]);self.assertIsNone(result["probability_bracket"])
        self.assertIsNone(result["probability"])

    def test_malformed_grids_and_mixed_origins(self):
        cases=[rows()[:-1],rows()+[rows()[0]],rows()+[rows()[0][:-2]+[".02","10"]]]
        for index,column,value in [(8,6,"0"),(0,6,"NaN"),(0,6,"inf"),(0,6,"-1"),
                                   (0,0,"2022-09-12"),(0,2,"2022-09-24"),(0,5,"1e9999"),
                                   (0,6,""),(0,3,"PLX"),(0,4,"unknown")]:
            z=rows();z[index][column]=value;cases.append(z)
        z=rows()[:1];z[0][4:]=["point","NA","100"];cases.append(z)
        for i,z in enumerate(cases):
            with self.subTest(i=i),self.assertRaises(ValueError):self.project(z)

    def test_unrelated_points_allowed_but_wrong_case_not_guessed(self):
        z=rows();z.append(["2022-09-05","2 wk ahead inc death","2022-09-17","PL","point","NA","101"])
        z.append(["2022-09-05","1 wk ahead inc case","2022-09-10","PL","point","NA","1"])
        self.assertEqual(len(self.project(z)["quantiles"]),23)

    def test_metadata_source_time_query_adversaries(self):
        b=raw(rows())
        cases=[("source","raw_sha256","c"*64),("source","git_blob","c"*40),
               ("source","raw_bytes",len(b)+1),("source","commit","c"*40),
               ("source","source_url","https://example.org/forecast.csv"),
               ("source","availability_basis","UNKNOWN"),("source","evidence_ref_sha256",""),
               ("source","observed_receipt_at","2022-09-06T00:00:00Z"),
               ("source","selected_commit_author_at","2022-09-08T00:00:00Z"),
               ("source","selected_commit_committed_at","2022-09-09T00:00:00Z"),
               ("source","selected_commit_committed_at","2022-09-04T00:00:00Z"),
               ("query","cutoff","2022-09-07T11:58:16Z"),("query","cutoff","2022-09-12T00:00:00Z"),
               ("query","threshold",True),("query","threshold",100.5),("query","threshold",-1),
               ("query","threshold",float("inf")),("query","comparator","GE"),
               ("case","target","inc case"),("case","target_end","2022-09-18"),
               ("case","origin","2022-09-06"),("case","horizon",True),("case","unit","persons")]
        for section,key,val in cases:
            v=body(b);v[section][key]=val
            with self.subTest(section=section,key=key,val=val),self.assertRaises(ValueError):
                ev.project_historical_quantile_view(v,b)
        for t in ("2022-09-18T00:00:00Z","2099-01-01T00:00:00Z"):
            v=body(b);v["as_of"]=t
            with self.assertRaises(ValueError):ev.project_historical_quantile_view(v,b)
        v=body(b);v["outcome"]=0
        with self.assertRaises(ValueError):ev.project_historical_quantile_view(v,b)

    def fixture(self,d,b=None,v=None):
        b=raw(rows()) if b is None else b;v=body(b) if v is None else v
        rp,mp,tp=d/"raw.csv",d/"manifest.json",d/"table.json"
        rp.write_bytes(b);tb=json.dumps(v).encode();tp.write_bytes(tb)
        mb=json.dumps({"schema":ev.QUANTILE_VIEW_MANIFEST,"table_sha256":sha256(tb).hexdigest(),
                       "table_bytes":len(tb)}).encode();mp.write_bytes(mb)
        return mp,sha256(mb).hexdigest(),tp,rp

    def test_reader_exact_snapshot_cli_gui_and_no_outcome_reads(self):
        with tempfile.TemporaryDirectory() as s:
            d=Path(s);args=self.fixture(d);(d/"protected-outcome.json").write_text("not read")
            calls=[]
            real=ev._local_bytes
            def watch(path,limit):
                calls.append(Path(path));return real(path,limit)
            with patch.object(ev,"_local_bytes",side_effect=watch):
                result=ev.read_historical_quantile_view(*args)
            self.assertEqual(calls,[args[0],args[2],args[3]])
            argv=["--ape2-manifest",str(args[0]),"--ape2-pin",args[1],"--ape2-table",str(args[2]),
                  "--ape2-quantile-view","--ape2-quantile-raw",str(args[3])]
            with redirect_stdout(io.StringIO()) as out:main(argv+["--ape2-cli"])
            self.assertEqual(out.getvalue().strip(),historical_bundle_text(result))
            with patch("ape.research_console_v2.historical_bundle_gui") as ui:
                main(argv);ui.assert_called_once_with(result)
            with patch("tkinter.Tk") as tk,patch("tkinter.Text") as text,patch("tkinter.ttk.Frame"),patch("tkinter.ttk.Label"),patch("tkinter.ttk.Scrollbar"):
                historical_bundle_gui(result)
                text.return_value.insert.assert_called_once_with("1.0",historical_bundle_text(result))
                text.return_value.configure.assert_any_call(state="disabled")
            for other in (["--ape2-version-only"],["--ape2-label-sensitivity"],
                          ["--bundle-cli"],["--kden-cli"],["--data-dir",s],
                          ["--question","Y>100"],["--historical-ledger",s],["--ape2-cohort-pin","c"*64]):
                with self.subTest(other=other),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                    main(argv+other)
            for bad in (argv[:-2],["--ape2-quantile-raw",str(args[3])]):
                with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):main(bad)

    def test_pins_and_malformed_csv_refused(self):
        with tempfile.TemporaryDirectory() as s:
            d=Path(s);mp,pin,tp,rp=self.fixture(d)
            rp.write_bytes(rp.read_bytes()+b"x")
            with self.assertRaises(ValueError):ev.read_historical_quantile_view(mp,pin,tp,rp)
            mp,pin,tp,rp=self.fixture(d);tp.write_bytes(tp.read_bytes()+b" ")
            with self.assertRaises(ValueError):ev.read_historical_quantile_view(mp,pin,tp,rp)
            mp,pin,tp,rp=self.fixture(d)
            with self.assertRaises(ValueError):ev.read_historical_quantile_view(mp,"0"*64,tp,rp)
            for b in (b"wrong,header\n1,2", raw(rows())+b'"unfinished'):
                args=self.fixture(d,b)
                with self.assertRaises(ValueError):ev.read_historical_quantile_view(*args)

if __name__=="__main__":unittest.main()
