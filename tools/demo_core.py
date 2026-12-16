"""Produce a deterministic, temporary R1 synthetic metadata experiment."""
import hashlib
import json
import pathlib
import sys
import tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from ape.core import canonical_json, code_fingerprint
from ape.cli import main

def fixtures(directory):
    directory = pathlib.Path(directory)
    data = directory / "observations.jsonl"
    rows = [{"entity":"SYNTH", "event_at":f"2025-08-0{i}T00:00:00Z",
             "available_at":f"2025-08-0{i}T01:00:00Z", "revision_id":"v1", "value":i % 2} for i in range(1, 6)]
    raw = ("\n".join(map(canonical_json, rows)) + "\n").encode()
    data.write_bytes(raw)
    manifest = json.loads((ROOT / "examples/dataset.json").read_text())
    manifest.update(sha256=hashlib.sha256(raw).hexdigest(), row_count=len(rows))
    spec = json.loads((ROOT / "examples/experiment.json").read_text())
    spec.update(dataset_sha256=manifest["sha256"], code_sha256=code_fingerprint(),
                hypothesis="Metadata-only infrastructure fixture; no predictive hypothesis evaluated")
    for name, obj in (("manifest",manifest),("spec",spec)):
        (directory / f"{name}.json").write_text(canonical_json(obj),encoding="utf-8")
    return data, manifest, spec

def demo():
    with tempfile.TemporaryDirectory() as tmp:
        data, _, spec = fixtures(tmp)
        d = pathlib.Path(tmp)
        args = ["--db",str(d/"registry.sqlite")]
        assert main(args+["register","--spec",str(d/"spec.json"),"--manifest",str(d/"manifest.json"),"--data",str(data)]) == 0
        assert main(args+["run",spec["research_id"]]) == 0
        assert main(args+["report",spec["research_id"]]) == 0

if __name__ == "__main__":
    demo()
