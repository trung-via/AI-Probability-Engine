import contextlib
import hashlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch
from ape import data as dataset
from ape.core import canonical_json, fingerprint, load_config, code_fingerprint, timestamp, parse_json, check
from ape.data import verify_dataset
from ape.research_memory import Registry
from ape.cli import main
from tools.demo_core import fixtures

class CoreR1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.data, self.manifest, self.spec = fixtures(self.root)
        self.registry = Registry(self.root / "registry.sqlite")
    def register(self):
        return self.registry.register(self.spec,self.manifest,self.data)
    def mutate_rows(self, action):
        rows = [json.loads(x) for x in self.data.read_text().splitlines()]
        action(rows)
        raw = ("\n".join(map(canonical_json,rows))+"\n").encode()
        self.data.write_bytes(raw)
        self.manifest.update(sha256=hashlib.sha256(raw).hexdigest(),row_count=len(rows))
        self.spec["dataset_sha256"] = self.manifest["sha256"]
    def test_canonical_order(self):
        self.assertEqual(fingerprint({"b":1,"a":2}),fingerprint({"a":2,"b":1}))
    def test_duplicate_json_keys(self):
        p = self.root/"bad.json"
        p.write_text('{"a":1,"a":2}')
        with self.assertRaises(ValueError): load_config(p)
    def test_nonfinite_config(self):
        p = self.root/"bad.json"
        p.write_text('{"a":NaN}')
        with self.assertRaises(ValueError): load_config(p)
    def test_fractional_future_cutoff(self):
        self.mutate_rows(lambda r:r[0].update(available_at="2026-01-01T00:00:00.0000001Z"))
        with self.assertRaisesRegex(ValueError, "timestamp"):
            self.register()
    def test_invalid_offset(self):
        for value in ("2026-01-01T00:00:00+00:60", "2026-01-01T00:00:00+24:00"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                timestamp(value)
    def test_valid_timestamp_precision_and_offset(self):
        self.assertEqual(timestamp("2026-01-01T07:00:00.123456+07:00"),
                         timestamp("2026-01-01T00:00:00.123456Z"))
        self.mutate_rows(lambda r:r[0].update(available_at="2026-01-01T00:00:00.000001Z"))
        with self.assertRaisesRegex(ValueError, "cutoff"):
            self.register()
    def test_exponent_overflow(self):
        for value in ("1e309", "-1e309"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "finite"):
                parse_json('{"a":'+value+'}')
        self.assertEqual(parse_json('{"a":1e3}'), {"a":1000.0})
    def test_oversized_numeric_observation(self):
        self.mutate_rows(lambda r:r[0].update(value=10**400))
        with self.assertRaisesRegex(ValueError, "invalid observation value"):
            self.register()
    def test_dataset_splits_only_on_lf_and_retains_exact_digest(self):
        raw = self.data.read_bytes().replace(b'"entity":"', b'"entity":"\\u2028', 1)
        raw = raw.replace(b"\\u2028", "\u2028".encode("utf-8"), 1)
        self.assertIn("\u2028".encode("utf-8"), raw)
        for variant in (raw, raw.removesuffix(b"\n"), raw.replace(b"\n", b"\r\n")):
            with self.subTest(raw=variant):
                self.data.write_bytes(variant)
                self.manifest["sha256"] = hashlib.sha256(variant).hexdigest()
                self.assertEqual(verify_dataset(self.manifest, self.data)["sha256"], self.manifest["sha256"])
        for malformed in (b"", raw + b"\n", raw.replace(b"\n", b"\r")):
            with self.subTest(malformed=malformed):
                self.data.write_bytes(malformed)
                self.manifest["sha256"] = hashlib.sha256(malformed).hexdigest()
                with self.assertRaises(ValueError):
                    verify_dataset(self.manifest, self.data)

    def test_dataset_size_bound_precedes_decode_and_reads_once(self):
        raw = self.data.read_bytes()
        with patch.object(dataset, "MAX_BYTES", len(raw)):
            self.assertEqual(verify_dataset(self.manifest, self.data)["rows"], self.manifest["row_count"])
        with patch.object(dataset, "MAX_BYTES", 8), patch.object(dataset, "Path") as path:
            reader = path.return_value.open.return_value.__enter__.return_value
            reader.read.return_value = b"\xff" * 9
            self.manifest["sha256"] = hashlib.sha256(reader.read.return_value).hexdigest()
            with self.assertRaisesRegex(ValueError, "byte limit"):
                verify_dataset(self.manifest, self.data)
            path.return_value.open.assert_called_once_with("rb")
            reader.read.assert_called_once_with(9)

    def test_invalid_contract_kind_fails_before_schema_path(self):
        with patch.object(pathlib.Path, "read_text", side_effect=AssertionError("read attempted")):
            for kind in ("unknown", "../contracts/dataset", "/tmp/dataset", [], None, True):
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "unsupported contract kind"):
                    check(kind, {})

    def test_hash_tampering(self):
        self.data.write_text("tampered")
        with self.assertRaisesRegex(ValueError,"hash mismatch"): self.register()
    def test_manifest_row_count(self):
        self.manifest["row_count"] += 1
        with self.assertRaisesRegex(ValueError,"row count"): self.register()
    def test_future_available(self):
        self.mutate_rows(lambda r:r[0].update(available_at="2027-01-01T00:00:00Z"))
        with self.assertRaisesRegex(ValueError,"cutoff"): self.register()
    def test_invalid_timestamp(self):
        self.mutate_rows(lambda r:r[0].update(event_at=1))
        with self.assertRaisesRegex(ValueError,"timestamp"): self.register()
    def test_duplicate_observation(self):
        self.mutate_rows(lambda r:r.append(r[0]))
        with self.assertRaisesRegex(ValueError,"duplicate"): self.register()
    def test_bad_rights(self):
        self.manifest["license_status"]="PENDING"
        with self.assertRaisesRegex(ValueError,"not authorized"): self.register()
    def test_spec_hash_mismatch(self):
        self.spec["dataset_sha256"]="f"*64
        with self.assertRaisesRegex(ValueError,"dataset mismatch"): self.register()
    def test_runtime_hash_mismatch(self):
        self.spec["code_sha256"]="f"*64
        with self.assertRaisesRegex(ValueError,"code fingerprint"): self.register()
    def test_research_cutoff(self):
        self.manifest["cutoff"]="2026-02-01T00:00:00Z"
        with self.assertRaisesRegex(ValueError,"after research cutoff"): self.register()
    def test_idempotent_and_conflict(self):
        self.assertEqual(self.register(),self.register())
        self.spec["seed"]=43
        with self.assertRaisesRegex(ValueError,"different content"): self.register()
    def test_report_reproducible(self):
        digest=self.register()
        r=self.registry.run(self.spec["research_id"])
        self.assertEqual(r,self.registry.run(self.spec["research_id"]))
        self.assertEqual(r,Registry(self.root/"registry.sqlite").report(self.spec["research_id"]))
        self.assertEqual(r["experiment_fingerprint"],digest)
        self.assertEqual(r["status"],"METADATA_VERIFIED")
        self.assertEqual(r["code_sha256"],code_fingerprint())
    def test_unknown_run(self):
        with self.assertRaisesRegex(ValueError,"unknown"): self.registry.run("unknown")
    def test_missing_report(self):
        with self.assertRaisesRegex(ValueError,"no run"): self.registry.report("unknown")
    def test_cli_end_to_end(self):
        base=["--db",str(self.root/"cli.sqlite")]
        calls=[["register","--spec",str(self.root/"spec.json"),"--manifest",str(self.root/"manifest.json"),"--data",str(self.data)],["run",self.spec["research_id"]],["report",self.spec["research_id"]]]
        outputs=[]
        for call in calls:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(base+call),0)
            outputs.append(json.loads(out.getvalue()))
        self.assertEqual(outputs[1],outputs[2])
        self.assertEqual(outputs[0]["fingerprint"],outputs[1]["experiment_fingerprint"])
