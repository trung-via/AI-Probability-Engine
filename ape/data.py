"""R1 JSONL synthetic dataset verification. External adapters are out of scope."""
import hashlib
from pathlib import Path
from .core import check, parse_json, timestamp, finite_number

# Match the existing bounded JSONL bundle intake (2 MiB).
MAX_BYTES = 2_097_152

def verify_dataset(manifest, path):
    check("dataset", manifest)
    if manifest["license_status"] not in ("SYNTHETIC", "VERIFIED"):
        raise ValueError("dataset usage not authorized")
    with Path(path).open("rb") as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("dataset exceeds byte limit")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest["sha256"]:
        raise ValueError("dataset hash mismatch")
    lines = raw.decode("utf-8").removesuffix("\n").split("\n")
    if len(lines) != manifest["row_count"]:
        raise ValueError("dataset row count mismatch")
    seen = set()
    cutoff = timestamp(manifest["cutoff"])
    for line in lines:
        row = parse_json(line)
        required = {"entity", "event_at", "available_at", "revision_id", "value"}
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError("invalid observation fields")
        if any(not isinstance(row[k], str) or not row[k].strip() for k in ("entity", "revision_id")):
            raise ValueError("invalid observation identifiers")
        event = timestamp(row["event_at"])
        available = timestamp(row["available_at"])
        if event > available or available > cutoff:
            raise ValueError("observation availability violates dataset cutoff")
        if not finite_number(row["value"]):
            raise ValueError("invalid observation value")
        key = (row["entity"], event, row["revision_id"])
        if key in seen:
            raise ValueError("duplicate observation")
        seen.add(key)
    return {"sha256": digest, "rows": len(lines), "format": "jsonl-r1"}
