"""P173/174 offline source registry and recovery classification, no network."""
from hashlib import sha256
from urllib.parse import urlsplit
from .core import fingerprint
from .forecast_contract import fields, identifier, integer, digest
from .validation import _utc

VERSION = "APE.SourceRegistry.v1"
SEMANTICS = ("source_family", "dataset_id", "cohort_id", "target_definition",
             "units", "timezone", "revision_policy", "availability_basis",
             "frequency", "transformation_id")
RECORD = ("semantics", "source_url", "license", "snapshot_sha256", "snapshot_bytes",
          "format", "adapter", "published_at", "availability_verification",
          "availability_evidence_ref", "retention")
VERIFICATION = ("DOCUMENTED_AS_PUBLISHED", "RETROSPECTIVE_PROXY", "UNKNOWN")
MAX_SNAPSHOT_BYTES = 2**40  # metadata bound only; no file acquisition

def _url(value):
    value = identifier(value)
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.fragment
            or any(c.isspace() or ord(c)<32 for c in value)):
        raise ValueError("credential-free HTTPS source URL required")
    return value

def seal_source(value):
    """Seal reported metadata; not proof of license, publication, or input bytes."""
    fields(value, RECORD)
    sem = value["semantics"]
    fields(sem, SEMANTICS)
    sem = {k: identifier(sem[k]) for k in SEMANTICS}
    av = value["availability_verification"]
    if av not in VERIFICATION:
        raise ValueError("invalid availability verification")
    ref = value["availability_evidence_ref"]
    if ref is not None:
        ref = identifier(ref)
    if av == "DOCUMENTED_AS_PUBLISHED" and ref is None:
        raise ValueError("documented availability requires evidence reference")
    if av == "UNKNOWN" and ref is not None:
        raise ValueError("unknown availability cannot assert verification evidence")
    retention = value["retention"]
    if retention not in ("ALLOWED", "UNKNOWN", "PROHIBITED"):
        raise ValueError("invalid retention status")
    license_name = identifier(value["license"])
    if license_name.upper() == "UNKNOWN" and retention == "ALLOWED":
        raise ValueError("unknown rights cannot assert allowed retention")
    body = {"version": VERSION, "semantics": sem, "source_url": _url(value["source_url"]),
            "license": license_name, "snapshot_sha256": digest(value["snapshot_sha256"]),
            "snapshot_bytes": integer(value["snapshot_bytes"], 1, MAX_SNAPSHOT_BYTES),
            "format": identifier(value["format"]), "adapter": identifier(value["adapter"]),
            "published_at": None if value["published_at"] is None else _utc(value["published_at"]),
            "availability_verification": av, "availability_evidence_ref": ref,
            "retention": retention,
            "semantic_sha256": fingerprint({"semantics": sem, "availability_verification": av}),
            "evidence_scope": "DECLARED_METADATA_NOT_AUTHENTICATED"}
    return {**body, "record_sha256": fingerprint(body)}

def verify_source(record):
    fields(record, (*RECORD, "version", "semantic_sha256", "evidence_scope", "record_sha256"))
    exact = seal_source({k: record[k] for k in RECORD})
    if exact != record:
        raise ValueError("source registry record mismatch")
    return exact

def verify_snapshot(record, raw):
    r = verify_source(record)
    if type(raw) is not bytes:
        raise ValueError("exact immutable raw bytes required")
    if len(raw) != r["snapshot_bytes"] or sha256(raw).hexdigest() != r["snapshot_sha256"]:
        raise ValueError("snapshot length or digest mismatch")
    return {"record_sha256": r["record_sha256"], "snapshot_sha256": r["snapshot_sha256"],
            "byte_count": len(raw), "status": "BYTES_MATCH_DECLARED_DIGEST"}

def registry(records):
    """Deduplicate exact records; group same semantics without claiming independence."""
    if type(records) is not list or len(records)>10000:
        raise ValueError("bounded registry list required")
    unique = {}
    for row in records:
        r=verify_source(row);unique[r["record_sha256"]]=r
    groups={}; snapshots={}
    for h,r in sorted(unique.items()):
        groups.setdefault(r["semantic_sha256"],[]).append(h)
        snapshots.setdefault(r["snapshot_sha256"],set()).add(r["semantic_sha256"])
    return {"version":VERSION,"records":list(unique[k] for k in sorted(unique)),
            "semantic_groups":groups,"duplicate_record_count":len(records)-len(unique),
            "same_bytes_conflicting_semantics":sorted(k for k,v in snapshots.items() if len(v)>1),
            "independence_verified":False}

def classify_recovery(before, after, transport, *, before_raw=None, after_raw=None):
    """Classify observed transport receipt; never fetch, retry or write a source.

    Exact raw equality supports byte continuity; differing bytes need a real
    canonical adapter comparison outside this metadata-only method. Changed
    semantic declarations never count as recovered same study.
    """
    b,a=verify_source(before),verify_source(after)
    fields(transport, ("attempts","schema_status"))
    attempts=transport["attempts"]
    if type(attempts) is not list or not 1<=len(attempts)<=32:
        raise ValueError("bounded transport attempt list required")
    redirects={301,302,303,307,308}
    previous=None
    for i,row in enumerate(attempts):
        fields(row,("url","status","location"))
        url=_url(row["url"])
        status=row["status"]
        if status is not None:status=integer(status,100,599)
        loc=row["location"]
        if status in redirects:
            loc=_url(loc)
        elif loc is not None:
            raise ValueError("location without redirect")
        if previous is not None and url!=previous:
            raise ValueError("redirect target does not match next observed request")
        if i==0 and url!=b["source_url"]:
            raise ValueError("transport must start with declared original source")
        if i<len(attempts)-1 and status is not None and (200<=status<300 or status in (401,403,451)):
            raise ValueError("cannot continue after terminal success or access denial")
        previous=loc
    schema=transport["schema_status"]
    if schema not in ("UNCHANGED","NORMALIZED","CHANGED","UNKNOWN"):
        raise ValueError("invalid schema status")
    last=attempts[-1]
    if before_raw is not None:verify_snapshot(b,before_raw)
    if after_raw is not None:verify_snapshot(a,after_raw)
    if last["status"] in (401,403,451):
        result="ACCESS_DENIED_NO_RECOVERY"
    elif last["status"]!=200:
        result="NO_SUCCESSFUL_RESPONSE"
    elif last["url"]!=a["source_url"]:
        raise ValueError("terminal response URL differs from recovered source")
    elif b["semantic_sha256"]!=a["semantic_sha256"] or schema=="CHANGED":
        result="NEW_STUDY_SEMANTICS_CHANGED"
    elif a["retention"]!="ALLOWED" or b["retention"]!="ALLOWED":
        result="RETENTION_UNVERIFIED_OR_PROHIBITED"
    elif b["snapshot_sha256"]!=a["snapshot_sha256"] or schema!="UNCHANGED" or b["format"]!=a["format"] or b["adapter"]!=a["adapter"]:
        result="CANONICAL_EQUIVALENCE_REVIEW_REQUIRED"
    elif before_raw is None or after_raw is None:
        result="REPORTED_DIGEST_MATCH_BYTES_UNVERIFIED"
    else:
        # Both byte digests checked. No external authentication is implied.
        if before_raw!=after_raw:raise ValueError("same digest but different bytes")
        result="EXACT_BYTES_DECLARED_SEMANTICS_MATCH"
    body={"version":"APE.SourceRecovery.v1","before_record_sha256":b["record_sha256"],
          "after_record_sha256":a["record_sha256"],"transport_sha256":fingerprint(transport),
          "status":result,"before_bytes_verified":before_raw is not None,
          "after_bytes_verified":after_raw is not None,
          "network_performed":False,"equivalence_authenticated":False,
          "formal_gate_advanced":False}
    return {**body,"receipt_sha256":fingerprint(body)}
