"""Independent synthetic fixtures; no source data or forecast labels."""
import csv, datetime, hashlib, io, json, tempfile, unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from ape import isd_source_quality_v1 as view
from ape import research_console_v2 as console
from ape.source_registry_v1 import seal_source

def rem(day,token,station="ZZZZ"):
    body=f"METAR {station} {day:02d}0000Z 14006KT CAVOK {token} Q1025 NOSIG="
    return f"MET{len(body):03d}"+body

def row(day,tmp,raw):
    return dict(STATION="99990099999",DATE=f"2030-02-{day:02d}T00:00:00",SOURCE="4",
                LATITUDE="1.0",LONGITUDE="2.0",REPORT_TYPE="FM-15",TMP=tmp,REM=raw)

def fixture(rows):
    out=io.StringIO(newline="")
    writer=csv.DictWriter(out,fieldnames=sorted(view.FIELDS));writer.writeheader();writer.writerows(rows)
    raw=out.getvalue().encode()
    m={"schema":view.MANIFEST,"scope":"SYNTHETIC_OFFLINE","archive_year":2030,
       "station":{"id":"99990099999","icao":"ZZZZ","latitude":"1","longitude":"2"},
       "first_date":"2030-02-01","last_date":"2030-02-12"}
    m["source_records"]=[seal_source({"semantics":view.source_semantics(m,t),
        "source_url":"https://example.invalid/ape/synthetic","license":"SYNTHETIC",
        "snapshot_sha256":hashlib.sha256(raw).hexdigest(),"snapshot_bytes":len(raw),
        "format":"CSV","adapter":view.SCHEMA,"published_at":None,
        "availability_verification":"UNKNOWN","availability_evidence_ref":None,
        "retention":"ALLOWED"}) for t in view.TRANSFORMS]
    return m,raw

def cases():
    return [row(1,"+0000,1",rem(1,"M00/M02")),row(2,"+0000,5",rem(2,"00/M02")),
        row(3,"+0010,1",rem(3,"01/M02")),row(4,"+0000,1",rem(4,"M01/M02")),
        row(5,"+0000,1",""),row(6,"+0000,1",rem(6,"M00/M02 00/00")),
        row(7,"+0000,1",rem(7,"///M02")),row(8,"+0000,1",rem(8,"M00/M02","YYYY")),
        row(9,"+0000,1",rem(10,"M00/M02")),row(10,"-0000,1",rem(10,"00/M02")),
        row(11,"+0000,1",rem(11,"M00/M02")),row(11,"+0000,1",rem(11,"00/M02")),
        row(12,"+0000,1",rem(12,"M00/M02")),row(12,"+0010,1",rem(12,"01/M02"))]

class SourceQualityTests(unittest.TestCase):
    def test_semantics_and_coverage(self):
        m,raw=fixture(cases());r=view.project_source_quality(m,raw);c=r["counts"]
        self.assertEqual(r["expected"],12);self.assertEqual(c["UNIQUE"],11);self.assertEqual(c["NUMERIC_CONFLICT"],1)
        for name in ("VERIFIED_M00","VERIFIED_00","VERIFIED_NONZERO","ABSENT_REM","AIR_TOKEN_AMBIGUOUS",
                     "AIR_TOKEN_ABSENT","STATION_MISMATCH","TIMESTAMP_MISMATCH","DUPLICATE_RAW_CONFLICT"):
            self.assertEqual(c["raw|"+name],1,name)
        self.assertEqual(c["raw|NUMERIC_TMP_CONFLICT"],2)
        self.assertEqual(c["sign_aware|RAW_UNVERIFIED"],8)
        self.assertEqual(c["sign_aware|REPORT_LE_ZERO"],1)
        self.assertEqual(c["sign_aware|AMBIGUOUS_ZERO"],1)
        self.assertEqual(c["sign_aware|REPORT_GT_ZERO"],1)
        self.assertIsNone(r["probability"])
        for k in ("new_job","issuance_authorized","source_authenticated","physical_truth_verified","availability_verified"):
            self.assertIs(r[k],False)
        self.assertTrue(r["same_bytes_different_semantics"])
    def test_nearest_and_missing_boundary_and_qc(self):
        rows=[row(1,"+0000,1",rem(1,"M00/M02")),
              {**row(2,"+0010,1",rem(2,"01/M02")),"DATE":"2030-02-01T23:50:00"},
              {**row(2,"+0000,1",rem(2,"M00/M02")),"DATE":"2030-02-02T00:10:00"},
              row(3,"+9999,1",rem(3,"M00/M02")),row(4,"+0000,2",rem(4,"M00/M02")),
              {**row(5,"+0000,1",rem(5,"M00/M02")),"LATITUDE":"1.1"},
              {**row(6,"+0000,1",rem(6,"M00/M02")),"STATION":"99990199999"},
              row(7,"+0000,1",rem(7,"M00/M02")),row(7,"+0000,1",rem(7,"M00/M02"))]
        m,raw=fixture(rows);r=view.project_source_quality(m,raw);c=r["counts"]
        self.assertEqual(c["UNIQUE"],3)
        self.assertEqual(c["raw|TIMESTAMP_MISMATCH"],1)  # earlier 23:50, not later 00:10
        self.assertEqual(c["raw|VERIFIED_M00"],2)
        self.assertEqual(c["tmp_or_qc_reject"],2)
        self.assertEqual(c["coordinate_reject"],1);self.assertEqual(c["station_reject"],1)
        self.assertEqual(c["NONE"],9)
        # New-year incomplete left window: only exact midnight is defensible.
        rows=[{**row(1,"+0000,1",rem(1,"M00/M02")),"DATE":"2030-01-01T00:05:00"}]
        m,raw=fixture(rows);m.update(first_date="2030-01-01",last_date="2030-01-01")
        m["source_records"]=[seal_source({**{k:r[k] for k in ("source_url","license","snapshot_sha256","snapshot_bytes","format","adapter","published_at","availability_verification","availability_evidence_ref","retention")},
            "semantics":view.source_semantics(m,t)}) for r,t in zip(m["source_records"],view.TRANSFORMS)]
        self.assertEqual(view.project_source_quality(m,raw)["counts"]["BOUNDARY_UNVERIFIED"],1)

    def test_raw_parser_controls(self):
        t=datetime.datetime(2030,2,1);a=rem(1,"M00/M02");b=a[6:]
        def packet(s):return f"MET{len(s):03d}"+s
        for raw,status in [(a,"VERIFIED_M00"),(packet(b.replace("M00/M02","M00/")),"VERIFIED_M00"),
                           (packet(b.replace("M00/M02","///M02")),"AIR_TOKEN_ABSENT"),
                           ("MET001"+b,"LENGTH_MISMATCH"),(packet(b+b),"MESSAGE_BOUNDARY_UNVERIFIED"),
                           (packet(b.replace("M00/M02","").replace("NOSIG","RMK M00/M02")),"AIR_TOKEN_ABSENT"),
                           (packet(b.replace("METAR","SPECI")),"NOT_ROUTINE_METAR"),
                           (packet(b.replace("M00/M02 Q1025 NOSIG","TEMPO M00/M02")),"AIR_TOKEN_ABSENT"),
                           (packet(b.replace("M00/M02 Q1025 NOSIG","Q//// M00/M02")),"AIR_TOKEN_ABSENT")]:
            with self.subTest(status=status):self.assertEqual(view.inspect_metar_rem(raw,"ZZZZ",t,"+0000")[0],status)
    def test_main_body_order_and_legal_variants(self):
        t=datetime.datetime(2030,2,1)
        def packet(groups):
            body="METAR ZZZZ 010000Z "+groups+"="
            return f"MET{len(body):03d}"+body
        # Independent review witnesses: never turn malformed/reordered/forecast
        # temperature-shaped words into a verified sign.
        for groups in ("M00/M02","14006KT CAVOK PROB30 M00/M02",
                       "M00/M02 14006KT CAVOK Q1025",
                       "14006KT CAVOK UNKNOWN M00/M02 Q1025",
                       "14006KT M00/M02 Q1025","14006KT CAVOK M00/M02 PROB30 Q1025",
                       "14006KT 1200 0500 0400 M00/M02 Q1025"):
            with self.subTest(groups=groups):
                self.assertNotIn(view.inspect_metar_rem(packet(groups),"ZZZZ",t,"+0000")[0],
                                 ("VERIFIED_M00","VERIFIED_00","VERIFIED_NONZERO"))
        for groups in ("14006KT CAVOK M00/M02 Q1025",
                       "AUTO VRB02MPS 9999NDV -SN BR BKN003 VV/// M00/M02 Q////",
                       "27020G35KT 180V240 1 1/2SM R01L/P6000FT -RA BKN008 M00/M02 A2992",
                       "00000KT P6SM CLR M00/M02 A////",
                       "/////KT //// // ////// M00/M02 Q1025",
                       "12008KT 2000 1000NW R05/1200U FZFG FEW///CB M00/M02 Q1025",
                       "AUTO 00000KT 0350 0250 R26R/0325D FG VV002 M00/M02 Q1025"):
            with self.subTest(groups=groups):
                self.assertEqual(view.inspect_metar_rem(packet(groups),"ZZZZ",t,"+0000")[0],"VERIFIED_M00")
    def test_pins_and_scope_adversaries(self):
        m,raw=fixture(cases())
        for mm,rr in [(m,raw+b" "),({**m,"p":.9},raw),({**m,"scope":"LIVE"},raw),
                      ({**m,"source_records":list(reversed(m["source_records"]))},raw),
                      ({**m,"last_date":"2030-02-13"},raw),({**m,"station":{**m["station"],"id":"12345699999"}},raw)]:
            with self.subTest():
                with self.assertRaises(ValueError):view.project_source_quality(mm,rr)
        with tempfile.TemporaryDirectory() as td:
            mp=Path(td)/"m.json";rp=Path(td)/"r.csv";mp.write_text(json.dumps(m));rp.write_bytes(raw)
            with self.assertRaises(ValueError):view.read_isd_source_quality(mp,"0"*64,rp)
            with self.assertRaises(ValueError):view.read_isd_source_quality("https://example.invalid/m.json","0"*64,rp)
    def test_read_only_consumer(self):
        m,raw=fixture(cases());r=view.project_source_quality(m,raw)
        with tempfile.TemporaryDirectory() as td:
            mp=Path(td)/"m.json";rp=Path(td)/"r.csv";mp.write_text(json.dumps(m));rp.write_bytes(raw)
            p=hashlib.sha256(mp.read_bytes()).hexdigest();args=["--isd-source-quality","--isd-manifest",str(mp),"--isd-pin",p,"--isd-raw",str(rp)]
            with patch.object(console,"ask_shared") as dispatch,redirect_stdout(io.StringIO()) as out:
                console.main(args+["--isd-cli"]);dispatch.assert_not_called()
            self.assertEqual(json.loads(out.getvalue()),r)
            with patch.object(console,"historical_bundle_gui") as gui,patch.object(console,"ask_shared") as dispatch:
                console.main(args);gui.assert_called_once_with(r);dispatch.assert_not_called()
            for extra in (["--mode","baseline"],["--question","x"],["--isd-pin",p],["--read-only"],
                          ["--result-out","new.json"],["--ape3-intelligence-summary"],["--kden-cli"]):
                with self.subTest(extra=extra),redirect_stderr(io.StringIO()),patch.object(view,"read_isd_source_quality") as reader:
                    with self.assertRaises(SystemExit):console.main(args+extra)
                    reader.assert_not_called()
            self.assertEqual(mp.read_bytes(),json.dumps(m).encode());self.assertEqual(rp.read_bytes(),raw)
    def test_gui_read_only_projection(self):
        m,raw=fixture(cases());r=view.project_source_quality(m,raw)
        with patch("tkinter.Tk"),patch("tkinter.Text") as body,patch("tkinter.ttk.Frame"),patch("tkinter.ttk.Label") as label,patch("tkinter.ttk.Scrollbar"),patch("tkinter.ttk.Button") as button:
            console.historical_bundle_gui(r)
            self.assertEqual(json.loads(body.return_value.insert.call_args.args[1]),r)
            self.assertEqual(body.return_value.configure.call_args.kwargs["state"],"disabled");button.assert_not_called()
            self.assertIn(r["scope_vi"],[x.kwargs.get("text") for x in label.call_args_list])
if __name__=="__main__":unittest.main()
