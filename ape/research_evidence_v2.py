"""APE 2.0 offline research Console projection. No forecast or ledger writes."""
from collections import Counter, defaultdict
from dataclasses import asdict, fields as dataclass_fields
from datetime import datetime, timezone
from hashlib import sha256

from .core import fingerprint
from .versioned_evidence import VersionRecord, VersionStore, MODES, utc
from .expert_ensemble_v1 import OfflineExpertEnsemble
from .ape2_benchmark import evaluate_frozen
from .ape2_diagnostics import triptych, threshold_decision
from .evidence_worksheet_v1 import review_worksheet
from .historical_evidence import _local_bytes, _json, _digest, _require

SCHEMA = "APE.ResearchEvidenceBundle.v2"
MANIFEST = "APE.ResearchEvidenceBundleManifest.v2"
LIMIT = 16 * 1024 * 1024

def _fields(obj, keys):
    _require(type(obj) is dict and set(obj)==set(keys.split()), "invalid research bundle fields")

def _past(v, as_of):
    t=utc(v)
    _require(t<=as_of, "future evidence/as-of timestamp")
    return t

def _source_receipts(rows):
    _require(type(rows) is list and rows, "source receipt references required")
    out=[]
    for r in rows:
        _fields(r,"lane artifact_sha256 description")
        _digest(r["artifact_sha256"])
        for k in ("lane","description"):
            _require(type(r[k]) is str and 0<len(r[k])<=2048, "invalid source receipt description")
        out.append(r)
    _require(len({r["lane"] for r in out})==len(out), "duplicate source receipt lane")
    return out

def _versions(v, as_of):
    _fields(v,"records queries conditional_queries")
    _require(type(v["records"]) is list and v["records"], "version records required")
    _require(type(v["queries"]) is list and v["queries"], "explicit version queries required")
    records=[]
    schema={f.name for f in dataclass_fields(VersionRecord)}|{"record_fingerprint"}
    for r in v["records"]:
        _require(type(r) is dict and set(r)==schema, "invalid version evidence contract")
        record=VersionRecord(**{k:x for k,x in r.items() if k!="record_fingerprint"})
        _require(record.fingerprint==_digest(r["record_fingerprint"]), "version record pin mismatch")
        for stamp in (record.issued_at,record.published_at,record.first_seen_at,record.label_mature_at):
            if stamp is not None:_past(stamp,as_of)
        if record.kind!="FORECAST":
            for stamp in (record.event_time,record.valid_time):_past(stamp,as_of)
        records.append(record)
    _require(len({(r.key,r.revision_id) for r in records})==len(records),"duplicate version timeline")
    store=VersionStore(records)
    keys=sorted({r.key for r in records})
    outputs=[];seen=set()
    for q in v["queries"]:
        _fields(q,"key cutoff")
        _past(q["cutoff"],as_of)
        modes=[store.query(q["key"],q["cutoff"],m) for m in MODES]
        key=store._key(q["key"])
        identity=(key,modes[0].cutoff)
        _require(identity not in seen,"duplicate version query")
        seen.add(identity)
        outputs.append({"key":list(key),"cutoff":modes[0].cutoff,
            "queries":{m.mode:asdict(m) for m in modes},
            "source_authentication":"CALLER_DECLARED_NOT_INDEPENDENTLY_VERIFIED"})
    # Explicit alternative assumption only. Never turns proxy source metadata
    # into a VERIFIED publication record or model feature. Restrict to
    # observations: no forecast or label path can consume this projection.
    _require(type(v["conditional_queries"]) is list, "conditional sensitivity queries must be explicit")
    conditional=[]
    seen_cond=set()
    for q in v["conditional_queries"]:
        _fields(q,"key cutoff assumption")
        _require(q["assumption"]=="ASSUME_CURRENT_VALUE_UNCHANGED_SINCE_DECLARED_PUBLICATION",
                 "unsupported document-version sensitivity assumption")
        t=_past(q["cutoff"],as_of);key=store._key(q["key"])
        _require((key,t) not in seen_cond,"duplicate conditional query");seen_cond.add((key,t))
        chain=store.history(key)
        record=next((r for r in reversed(chain) if r.kind=="OBSERVATION" and
            r.availability_status=="PROXY" and r.published_at is not None and utc(r.published_at)<t and
            utc(r.event_time)<t and utc(r.valid_time)<t and (r.issued_at is None or utc(r.issued_at)<t)),None)
        conditional.append({"key":list(key),"cutoff":q["cutoff"],"assumption":q["assumption"],
                            "selected":None if record is None else record.revision_id,
                            "value":None if record is None else record.value,"usable_as_strict_pit":False,
                            "availability_basis":"PROXY_SENSITIVITY_ONLY","eligible_for_as_of":False})
    return {"timeline":[{"key":list(k),"versions":[asdict(r)|{"record_fingerprint":r.fingerprint}
                        for r in store.history(k)]} for k in keys],
            "record_counts":dict(Counter(r.availability_status for r in records)),
            "independently_verified_records":0,"publication_status_scope":"DECLARED_SOURCE_EVIDENCE_NOT_AUTHENTICATED",
            "queries":outputs,"conditional_publication_sensitivity":conditional}

def _ensemble(v, as_of):
    _fields(v,"scope checkpoint checkpoint_sha256 cutoffs")
    _require(v["scope"]=="SYNTHETIC_FIXTURE","only explicit offline synthetic ensemble checkpoint supported")
    cp=v["checkpoint"]
    _require(type(cp) is dict and cp.get("sha256")==_digest(v["checkpoint_sha256"]), "ensemble checkpoint pin mismatch")
    obj=OfflineExpertEnsemble.restore(cp)
    journal=obj.checkpoint()["journal"]["events"]
    # Entire snapshot is bounded by as_of; past query views additionally
    # omit equal/future receipts via the existing delayed journal methods.
    for e in journal:
        if e["kind"]=="PREDICT":_past(e["prediction"]["cutoff"],as_of)
        else:
            _past(e["received_at"],as_of)
            _past(e["label"]["available_at"],as_of)
    _require(type(v["cutoffs"]) is list and v["cutoffs"],"explicit ensemble cutoffs required")
    cutoffs=[_past(c,as_of) for c in v["cutoffs"]]
    _require(cutoffs==sorted(set(cutoffs)),"cutoffs must be ordered and distinct")
    views=[]
    for cutoff, t in zip(v["cutoffs"],cutoffs):
        visible=[e for e in journal if (e["kind"]=="PREDICT" and utc(e["prediction"]["cutoff"])<=t)
                 or (e["kind"]=="RECEIVE" and utc(e["received_at"])<t)]
        views.append({"cutoff":cutoff,"events":visible,"scores_first_observed":obj.scores(cutoff),
            "weight_trace_first_observed":obj.weight_trace(cutoff),"pending":obj.pending(cutoff),
            "latest_label_revision_sensitivity_only":obj.revision_sensitivity(cutoff),
            "event_counts":dict(Counter(e.get("disposition",e["kind"]) for e in visible))})
    return {"scope":v["scope"],"checkpoint_sha256":cp["sha256"],"journal_sha256":cp["journal"]["sha256"],
            "config":cp["config"],"views":views,"checkpoint_restored_exact":obj.checkpoint()==cp,
            "future_receipt_policy":"strictly before view cutoff; predictions at cutoff visible"}

def _benchmark(v, as_of):
    _fields(v,"manifest prediction_sha256 labels released_at report_sha256 diagnostics_sha256 thresholds alert_threshold")
    # The declaration is a contract even when there are no complete-case
    # labels and triptych() will not be called. Mirror its grid validation.
    thresholds=v["thresholds"]
    _require(type(thresholds) in (list,tuple) and 0<len(thresholds)<=100 and
             all(type(t) in (int,float) and 0<=t<=1 for t in thresholds) and
             list(thresholds)==sorted(set(thresholds)),
             "thresholds must be ordered unique finite probabilities")
    _require(type(v["alert_threshold"]) in (int,float) and 0<=v["alert_threshold"]<=1,"invalid alert threshold")
    _past(v["released_at"],as_of)
    m=v["manifest"]
    _require(type(m) is dict and type(m.get("task")) is dict and m["task"].get("scope")=="SYNTHETIC_FIXTURE","only explicit offline synthetic benchmark supported")
    _past(m["frozen_at"],as_of)
    report=evaluate_frozen(m,_digest(v["prediction_sha256"]),v["labels"],released_at=v["released_at"])
    _require(report["report_sha256"]==_digest(v["report_sha256"]), "benchmark report differs")
    _require("all" not in m["task"]["holdout_groups"], "reserved overall diagnostic group")
    # Reconstruct the exact complete-case cohort, preserving label release order.
    by_id={r["event_id"]:r for r in m["rows"]}
    pairs=defaultdict(lambda:defaultdict(list))
    comparable=[]
    for label in v["labels"]:
        if label["y"] is None:continue
        row=by_id[label["event_id"]]
        _past(row["origin"],as_of);_past(row["target_end"],as_of);_past(label["available_at"],as_of)
        if not all(p is not None for p in row["p"].values()):continue
        comparable.append({"event_id":row["event_id"],"source_group":row["source_group"],"source_sha":row["source_sha"],
                           "cutoff":row["cutoff"],"target_end":row["target_end"],"version_sha":label["version_sha"],
                           "available_at":label["available_at"],"y":label["y"],"p":row["p"]})
        for arm in m["task"]["arms"]:
            for group in (row["source_group"],"all"):
                pairs[group][arm].append((row["p"][arm],label["y"]))
    _require(len(comparable)==report["complete_case"],"diagnostic cohort mismatch")
    diagnostic={g:{arm:triptych([p for p,y in pr],[y for p,y in pr],thresholds=v["thresholds"],
                                epsilon=m["task"]["epsilon"]) for arm,pr in arm_pairs.items()}
                for g,arm_pairs in pairs.items()}
    _require(fingerprint(diagnostic)==_digest(v["diagnostics_sha256"]),"diagnostic result differs")
    alerts={g:{arm:threshold_decision([p for p,y in pr],[y for p,y in pr],policy="THRESHOLD",
                                       threshold=v["alert_threshold"]) for arm,pr in arm_pairs.items()}
            for g,arm_pairs in pairs.items()}
    return {"scope":"SYNTHETIC_FIXTURE","prediction_sha256":v["prediction_sha256"],"report":report,
            "diagnostics":diagnostic,"threshold_alerts":alerts,"alert_threshold":v["alert_threshold"],
            "complete_case_rows":comparable,"note":"CORP/PAV is diagnostic; NO_ALERT independent; no test p adjustment"}

def project_research_evidence(body):
    _fields(body,"schema as_of versioned ensemble benchmark worksheet source_receipts")
    _require(body["schema"]==SCHEMA,"unsupported research bundle schema")
    as_of=utc(body["as_of"])
    _require(as_of<=datetime.now(timezone.utc),"future evidence snapshot")
    # Evaluate only explicit supplied artifacts, never look up external source paths.
    result={"schema":SCHEMA,"status":"PINNED_OFFLINE_RESEARCH_NOT_AUTHENTICATED","as_of":body["as_of"],
            "source_receipts":_source_receipts(body["source_receipts"]),
            "versioned":_versions(body["versioned"],as_of),
            "ensemble":_ensemble(body["ensemble"],as_of),
            "benchmark":_benchmark(body["benchmark"],as_of),
            "worksheet":None if body["worksheet"] is None else review_worksheet(body["worksheet"]),
            "formal_gate_advanced":False,"probability_issued":False,"default_changed":False,"job_created":False}
    if body["worksheet"] is not None:_past(body["worksheet"]["as_of"],as_of)
    return {**result,"projection_sha256":fingerprint(result)}

def read_research_evidence(manifest_path, expected_manifest_sha256, table_path):
    digest=_digest(expected_manifest_sha256)
    mraw=_local_bytes(manifest_path,65536)
    _require(sha256(mraw).hexdigest()==digest,"manifest SHA mismatch")
    m=_json(mraw)
    _fields(m,"schema table_sha256 table_bytes")
    _require(m["schema"]==MANIFEST and type(m["table_bytes"]) is int and
             0<m["table_bytes"]<=LIMIT,"invalid research evidence manifest")
    raw=_local_bytes(table_path,LIMIT)
    _require(len(raw)==m["table_bytes"] and sha256(raw).hexdigest()==_digest(m["table_sha256"]),
             "research evidence SHA/size mismatch")
    result=project_research_evidence(_json(raw))
    return {**result,"manifest_sha256":digest,"table_sha256":m["table_sha256"]}
