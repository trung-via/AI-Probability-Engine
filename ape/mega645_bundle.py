"""Offline shape and integrity checks for a caller-supplied Mega 6/45 bundle."""

import hashlib
import re

from .core import fingerprint, parse_json, timestamp

VERSION = "APE.Mega645Bundle.v1"
PRODUCT = "MEGA_6_45"
MAX_BYTES = 2_097_152
MAX_ROWS = 20_000
RIGHTS_SCOPE = "LOCAL_EXPLORATORY_ANALYSIS_ONLY"
_MANIFEST = {"version", "product", "rule_version", "cutoff", "raw_sha256", "source_ref",
             "rights_scope", "rights_evidence_ref", "inventory_ref", "inventory"}
_ROW = {"draw_id", "revision", "event_at", "available_at", "numbers", "source_ref"}


def _match(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def _reference(value):
    # References are opaque and never dereferenced or echoed.
    return _match(value, r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _utc(value):
    if not _match(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z"):
        raise ValueError("known UTC timestamp required")
    return timestamp(value)


def _inventory(items):
    if type(items) is not list or not 1 <= len(items) <= MAX_ROWS:
        raise ValueError("invalid expected inventory")
    lookup = {}
    previous = None
    for item in items:
        if (type(item) is not dict or any(type(k) is not str for k in item)
                or set(item) != {"draw_id", "gap_evidence_ref"}):
            raise ValueError("invalid inventory fields")
        draw_id = item["draw_id"]
        if not _match(draw_id, r"[0-9]{5}") or draw_id == "00000":
            raise ValueError("invalid draw ID")
        number = int(draw_id)
        if previous is not None and number != previous + 1:
            raise ValueError("inventory not contiguous including documented gaps")
        gap = item["gap_evidence_ref"]
        if gap is not None and not _reference(gap):
            raise ValueError("gap evidence reference required")
        lookup[draw_id] = gap
        previous = number
    return lookup


def verify_draw_bundle(manifest, raw):
    """Verify caller-supplied bytes and metadata shape; never authorize collection."""
    if (type(manifest) is not dict or any(type(k) is not str for k in manifest)
            or set(manifest) != _MANIFEST
            or type(manifest["version"]) is not str or manifest["version"] != VERSION
            or type(manifest["product"]) is not str or manifest["product"] != PRODUCT
            or any(not _reference(manifest[key]) for key in
                   ("rule_version", "source_ref", "inventory_ref"))):
        raise ValueError("invalid manifest")
    if (type(manifest["rights_scope"]) is not str or manifest["rights_scope"] != RIGHTS_SCOPE
            or not _reference(manifest["rights_evidence_ref"])):
        raise ValueError("explicit local rights evidence reference required")
    cutoff = _utc(manifest["cutoff"])
    expected = _inventory(manifest["inventory"])
    if not any(gap is None for gap in expected.values()):
        raise ValueError("inventory has no observed draw")
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("raw bundle size or type invalid")
    digest = hashlib.sha256(raw).hexdigest()
    if not _match(manifest["raw_sha256"], r"[0-9a-f]{64}") or manifest["raw_sha256"] != digest:
        raise ValueError("raw artifact hash mismatch")

    # Format is UTF-8 JSON objects separated by LF, one nonblank row each.
    try:
        lines = raw.decode("utf-8").removesuffix("\n").split("\n")
    except UnicodeError:
        raise ValueError("invalid JSONL encoding") from None
    if not 1 <= len(lines) <= MAX_ROWS:
        raise ValueError("revision row budget exceeded")
    seen = {}
    for line in lines:
        try:
            row = parse_json(line)
        except (ValueError, RecursionError):
            raise ValueError("invalid JSONL row") from None
        if type(row) is not dict or set(row) != _ROW or not _reference(row["source_ref"]):
            raise ValueError("invalid draw fields")
        draw_id = row["draw_id"]
        if type(draw_id) is not str or draw_id not in expected or expected[draw_id] is not None:
            raise ValueError("unexpected or gap draw ID")
        numbers = row["numbers"]
        if (type(numbers) is not list or len(numbers) != 6
                or any(type(n) is not int or not 1 <= n <= 45 for n in numbers)
                or len(set(numbers)) != 6):
            raise ValueError("draw must contain six distinct integers from 1 to 45")
        event = _utc(row["event_at"])
        available = _utc(row["available_at"])
        if not event <= available <= cutoff:
            raise ValueError("draw violates declared as-of cutoff")
        revision = row["revision"]
        if type(revision) is not int or not 1 <= revision <= MAX_ROWS:
            raise ValueError("invalid revision number")
        resolved = seen.setdefault(draw_id, {})
        if revision in resolved:
            raise ValueError("duplicate or conflicting draw revision")
        resolved[revision] = event, available

    last_event = None
    for draw_id, gap in expected.items():
        if gap is not None:
            continue
        chain = seen.get(draw_id)
        if not chain or sorted(chain) != list(range(1, len(chain) + 1)):
            raise ValueError("missing draw or revision")
        event, available = chain[1]
        if last_event is not None and event <= last_event:
            raise ValueError("draw chronology invalid")
        last_event = event
        for revision in range(2, len(chain) + 1):
            next_event, next_available = chain[revision]
            if next_event != event or next_available <= available:
                raise ValueError("revision event or publication conflict")
            available = next_available

    return {"version": VERSION, "status": "BYTES_AND_ASSERTED_METADATA_CHECKED",
            "raw_sha256": digest, "manifest_sha256": fingerprint(manifest), "draw_count": len(seen), "revision_rows": len(lines),
            "documented_gaps": len(expected) - len(seen),
            "rights_independently_verified": False,
            "provenance_independently_verified": False,
            "point_in_time_independently_verified": False,
            "formal_g06_evaluated": False, "g06": "WAIT"}
