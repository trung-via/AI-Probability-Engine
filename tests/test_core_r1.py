import contextlib
import hashlib
import io
import json
import pathlib
import tempfile
import unittest
from ape.core import canonical_json, fingerprint, load_config, code_fingerprint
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
