import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from ape.historical_evidence import read_bundle, SCHEMA
from ape.research_console_v2 import main
from contextlib import redirect_stdout, redirect_stderr
import io


def row():
    return dict(domain="energy", event_id="AECI:2024-07-01:peakq90", site="AECI",
                split="held", source_version="archive", source_sha="a"*64,
                label_version_sha="b"*64, cutoff="2024-07-01T17:00:00Z",
                available_at=None, label_mature_at="2024-07-03T23:00:00Z", y=0,
                y_first=None, y_revised=None, decision="C", reason="historical",
                availability_note="unknown vintage", A0=.3, A1=.2, A2=None,
                A3=.2, A4=.2, A5=.25, A6=None, A7=None, extra={})


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.m = self.dir/"manifest.json"
        self.t = self.dir/"table.json"

    def package(self, rows, **overrides):
        self.t.write_bytes(json.dumps(rows).encode())
        m = dict(schema=SCHEMA, table_bytes=self.t.stat().st_size,
                 table_sha256=hashlib.sha256(self.t.read_bytes()).hexdigest(),
                 domain_counts={"energy":len(rows)}) | overrides
        self.m.write_bytes(json.dumps(m).encode())
        self.pin = hashlib.sha256(self.m.read_bytes()).hexdigest()

    def read(self):
        return read_bundle(self.m, self.pin, self.t)

    def test_read_and_cli_parity_no_effect(self):
        r=row()
        self.package([r])
        expected=self.read()
        self.assertEqual(expected["rows"][0]["availability_status"], "UNKNOWN")
        self.assertAlmostEqual(expected["statistics"]["energy"]["arms"]["A1"]["brier"], .04)
        out=io.StringIO()
        before={p.name:p.read_bytes() for p in self.dir.iterdir()}
        with redirect_stdout(out):
            main(["--bundle-manifest",str(self.m),"--bundle-pin",self.pin,
                  "--bundle-table",str(self.t),"--bundle-cli"])
        self.assertEqual(json.loads(out.getvalue()),expected)
        self.assertEqual({p.name:p.read_bytes() for p in self.dir.iterdir()},before)

    def test_wrong_pin_and_changed_table(self):
        self.package([row()])
        with self.assertRaisesRegex(ValueError,"manifest SHA"):
            read_bundle(self.m,"0"*64,self.t)
        self.t.write_bytes(self.t.read_bytes().replace(b'archive',b'changed'))
        with self.assertRaisesRegex(ValueError,"table SHA"):
            self.read()

    def test_duplicate_and_schema(self):
        self.package([row(),row()])
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.read()
        self.package([row()],schema="new")
        with self.assertRaisesRegex(ValueError,"schema"):
            self.read()

    def test_invalid_fields(self):
        for patch in ({"domain":"coastal"},{"event_id":"rain:2024-01-01"},{"site":"OTHER"},{"event_id":"AECI:2999-01-01:peakq90"},
                      {"available_at":"2024-07-02T00:00:00Z"},{"cutoff":"2999-01-01T00:00:00Z"},
                      {"A2":.2},{"A3":float("nan")},{"y":False},{"A1":True},
                      {"source_sha":"xyz"},{"source_version":2},{"unknown":1}):
            with self.subTest(patch=patch):
                self.package([row()|patch])
                with self.assertRaises(ValueError):self.read()

    def test_missing_label_is_not_zero(self):
        self.package([row()|{"y":None}])
        result=self.read()
        self.assertEqual(result["rows"][0]["label_status"],"UNKNOWN")
        s=result["statistics"]["energy"]
        self.assertEqual(s["missing_labels"],1)
        self.assertEqual(s["arms"]["A1"],{"n":0,"brier":None,"diagnostic_at_half_not_original_policy":None})
        self.assertIsNone(s["arms"]["A2"]["brier"])

    def test_generic_site_and_diagnostic(self):
        self.package([row()|{"site":"NEW_REGION","event_id":"NEW_REGION:2024-07-01:peakq90","y":1}])
        result=self.read()
        a=result["statistics"]["energy"]["arms"]["A1"]
        self.assertEqual(a["diagnostic_at_half_not_original_policy"],{"threshold":.5,"TP":0,"FN":1,"FP":0,"TN":0})
        self.assertIsNone(result["rows"][0]["FN"])
        self.assertEqual(result["statistics"]["energy"]["paired_descriptive_vs_A1"]["A2"]["n"],0)

    def test_symlink_refusal_if_available(self):
        self.package([row()])
        link=self.dir/"alias.json"
        try:
            link.symlink_to(self.t)
        except (OSError,NotImplementedError):
            self.skipTest("symlink not available on host")
        with self.assertRaisesRegex(ValueError,"link/reparse"):
            read_bundle(self.m,self.pin,link)

    def test_conflicting_console_modes_refused(self):
        self.package([row()])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--bundle-manifest",str(self.m),"--bundle-pin",self.pin,
                  "--bundle-table",str(self.t),"--bundle-cli","--question","bad"])
