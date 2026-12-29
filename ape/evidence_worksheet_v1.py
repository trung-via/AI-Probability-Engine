"""P1500 W11 optional read-only research worksheet prototype, no forecast authority."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re

from ape.core import fingerprint, canonical_json
from ape.versioned_evidence import utc as strict_utc
from ape.historical_evidence import _local_bytes, _json
from ape.probability_question_v2 import review_model_intent_v2

SCHEMA = "APE.OfflineEvidenceWorksheet.v1"
MANIFEST = "APE.OfflineEvidenceWorksheetManifest.v1"

def fields(v, expected):
    if type(v) is not dict or set(v)!=set(expected.split()):
        raise ValueError("unexpected worksheet fields")

def bounded_text(v):
    if type(v) is not str or not v.strip() or len(v)>2048:
        raise ValueError("invalid worksheet text")

def digest(v):
    if type(v) is not str or re.fullmatch("[0-9a-f]{64}",v) is None:
        raise ValueError("invalid worksheet digest")
    return v

def moment(v):
    return None if v is None else strict_utc(v)

def utc(v):
    return None if v is None else v.isoformat().replace("+00:00","Z")

def review_worksheet(body):
    """Derive presentation from declared facts, not source authentication.

    The exact intent review is recomputed but never used as confirmation.
    A public timestamp claim requires external validation even if the
    content hash matches. Equal cutoff timestamps are ambiguous here.
    """
    fields(body,"schema scope question event_definition cutoff as_of base_rate_evidence_limits prior_model_knowledge review_envelope expected_review_sha256 sources proposed_direction limitations")
    if body["schema"]!=SCHEMA or body["scope"] not in ("SYNTHETIC_OFFLINE","HISTORICAL_REVIEW_ONLY"):
        raise ValueError("unsupported worksheet mode")
    for key in ("question","event_definition","base_rate_evidence_limits","limitations"):bounded_text(body[key])
    if body["prior_model_knowledge"] not in ("UNKNOWN","POSSIBLY_AFTER_CUTOFF","NO_MODEL_USED"):
        raise ValueError("cannot assert PIT model knowledge")
    if body["proposed_direction"] not in ("SUPPORT","COUNTER","UNCERTAIN","NO_ESTIMATE"):
        raise ValueError("only nonnumeric research proposals allowed")
    cutoff=moment(body["cutoff"]);as_of=moment(body["as_of"])
    if cutoff is None or as_of is None or cutoff>as_of or as_of>datetime.now(timezone.utc):raise ValueError("invalid cutoff/as-of chronology")
    if body["review_envelope"] is None:
        if body["expected_review_sha256"] is not None:raise ValueError("orphan intent review pin")
        review=None
    else:
        if type(body["review_envelope"]) is not dict or body["question"]!=body["review_envelope"].get("utterance"):raise ValueError("intent review question mismatch")
        review=review_model_intent_v2(body["review_envelope"])
        if digest(body["expected_review_sha256"])!=review.get("review_sha256"):
            raise ValueError("review pin mismatch")
    if type(body["sources"]) is not list or len(body["sources"])>64:raise ValueError("bounded evidence rows")
    rows=[];seen=set()
    for row in body["sources"]:
        fields(row,"source_id source_version content_sha256 evidence_ref published_at first_seen_at proof_sha256 time_evidence_type relation independence_group support_summary limitations")
        for key in ("source_id","source_version","evidence_ref","independence_group","support_summary","limitations"):
            bounded_text(row[key])
        content=digest(row["content_sha256"])
        if not row["evidence_ref"].startswith(("https://","urn:synthetic:")):
            raise ValueError("evidence locator must be inert HTTPS or synthetic URN")
        if row["evidence_ref"].startswith("urn:synthetic:") and body["scope"]!="SYNTHETIC_OFFLINE":
            raise ValueError("synthetic evidence not historical")
        if row["time_evidence_type"] not in ("PUBLICATION_RECEIPT_DECLARED","FIRST_SEEN_RECEIPT_DECLARED","PROXY","UNKNOWN"):
            raise ValueError("unsupported source timing claim")
        if row["relation"] not in ("SUPPORT","COUNTER","NEUTRAL"):
            raise ValueError("unsupported evidence relation")
        identity=(row["source_id"],row["source_version"])
        if identity in seen:raise ValueError("duplicate version evidence")
        seen.add(identity)
        pub,first=moment(row["published_at"]),moment(row["first_seen_at"])
        if any(t is not None and t>as_of for t in (pub,first)):
            raise ValueError("future evidence timestamp")
        if row["time_evidence_type"]=="PUBLICATION_RECEIPT_DECLARED":
            if pub is None:raise ValueError("publication receipt requires timestamp")
            digest(row["proof_sha256"])
            t=pub
        elif row["time_evidence_type"]=="FIRST_SEEN_RECEIPT_DECLARED":
            if first is None:raise ValueError("first seen receipt requires timestamp")
            digest(row["proof_sha256"])
            t=first
        else:
            if row["proof_sha256"] is not None:digest(row["proof_sha256"])
            t=pub
        if t is not None and t>cutoff:status="POST_CUTOFF"
        elif t==cutoff:status="AT_CUTOFF_UNORDERED"
        elif row["time_evidence_type"]=="UNKNOWN":status="UNKNOWN"
        elif row["time_evidence_type"]=="PROXY":status="PROXY"
        elif row["time_evidence_type"]=="FIRST_SEEN_RECEIPT_DECLARED":status="PRE_CUTOFF_OBSERVED_DECLARED"
        else:status="PRE_CUTOFF_PUBLICATION_DECLARED"
        rows.append({**row,"published_at":utc(pub),"first_seen_at":utc(first),
                     "availability_status":status,"externally_verified":False})
    stats=Counter(r["availability_status"] for r in rows)
    declared=[r for r in rows if r["availability_status"].startswith("PRE_CUTOFF")]
    result={"schema":SCHEMA,"scope":body["scope"],"status":"RESEARCH_PROPOSAL_ONLY_NOT_AUTHENTICATED",
            "question":body["question"],"event_definition":body["event_definition"],"cutoff":utc(cutoff),"as_of":utc(as_of),
            "base_rate_evidence_limits":body["base_rate_evidence_limits"],"prior_model_knowledge":body["prior_model_knowledge"],
            "proposed_direction":body["proposed_direction"],"limitations":body["limitations"],"source_rows":rows,
            "availability_counts":dict(stats),"declared_pre_cutoff_count":len(declared),
            "external_verified_count":0,"external_verified_rate":None,
            "declared_support_independence_groups":sorted({r["independence_group"] for r in declared if r["relation"]=="SUPPORT"}),
            "declared_counter_independence_groups":sorted({r["independence_group"] for r in declared if r["relation"]=="COUNTER"}),
            "review_status":None if review is None else review["status"],
            "review_sha256":None if review is None else review["review_sha256"],
            "probability":None,"issuance_authorized":False,"new_job":False,"confirmation_authorized":False}
    return {**result,"worksheet_review_sha256":fingerprint(result)}

def read_worksheet(manifest_path, expected_manifest_sha256, worksheet_path):
    """Opt-in local pin; PR97 path rules unchanged, no network lookup."""
    pin=digest(expected_manifest_sha256)
    mraw=_local_bytes(manifest_path,65536)
    if sha256(mraw).hexdigest()!=pin:raise ValueError("manifest SHA mismatch")
    m=_json(mraw)
    fields(m,"schema worksheet_sha256 worksheet_bytes")
    if m["schema"]!=MANIFEST or type(m["worksheet_bytes"]) is not int or not 0<m["worksheet_bytes"]<=512*1024:
        raise ValueError("worksheet manifest contract")
    raw=_local_bytes(worksheet_path,512*1024)
    if len(raw)!=m["worksheet_bytes"] or sha256(raw).hexdigest()!=digest(m["worksheet_sha256"]):
        raise ValueError("worksheet SHA/size mismatch")
    result=review_worksheet(_json(raw))
    return {**result,"manifest_sha256":pin,"worksheet_sha256":m["worksheet_sha256"]}

def main(argv=None):
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True,type=Path)
    p.add_argument("--pin",required=True)
    p.add_argument("--worksheet",required=True,type=Path)
    a=p.parse_args(argv)
    try: result=read_worksheet(a.manifest,a.pin,a.worksheet)
    except (OSError,ValueError,TypeError,RecursionError,OverflowError):p.error("invalid pinned worksheet")
    print(canonical_json(result))

if __name__=="__main__":
    main()
