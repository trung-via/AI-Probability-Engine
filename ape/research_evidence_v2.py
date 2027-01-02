"""APE 2.0 offline research Console projection. No forecast or ledger writes."""
from collections import Counter, defaultdict
from dataclasses import asdict, fields as dataclass_fields
from datetime import date, datetime, time, timezone, timedelta
from hashlib import sha256, sha1
from decimal import Decimal
import csv
import io
import math
import unicodedata
import re

from .core import fingerprint
from .versioned_evidence import VersionRecord, VersionStore, MODES, utc
from .expert_ensemble_v1 import OfflineExpertEnsemble
from .ape2_benchmark import evaluate_frozen
from .ape2_diagnostics import triptych, threshold_decision
from .evidence_worksheet_v1 import review_worksheet
from .historical_evidence import _local_bytes, _json, _digest, _require
from .mathematics import binary_brier
from math import fsum

SCHEMA = "APE.ResearchEvidenceBundle.v2"
MANIFEST = "APE.ResearchEvidenceBundleManifest.v2"
VERSION_VIEW_SCHEMA = "APE.VersionedEvidenceView.v1"
VERSION_VIEW_MANIFEST = "APE.VersionedEvidenceViewManifest.v1"
LABEL_VIEW_SCHEMA = "APE.MonthlyReleaseLabelSensitivityView.v1"
LABEL_VIEW_MANIFEST = "APE.MonthlyReleaseLabelSensitivityViewManifest.v1"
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

def _p1600_source_audit(audit, versioned, as_of):
    """Derive per-version cutoff decisions; never certify external provenance.

    Four exact audited versions are declared by the caller, not inferred from
    the number of queries. Published metadata and archive notes do not change
    a VersionStore decision. The pinned table verifies bytes of this report,
    not the authenticity of external publication/observed-time claims.
    """
    _fields(audit, "scope rows")
    scope=audit["scope"]
    _require(scope in ("SYNTHETIC_FIXTURE","HISTORICAL_REVIEW_ONLY"),"invalid source audit scope")
    rows=audit["rows"]
    _require(type(rows) is list and len(rows)==4,"exactly four source versions required")
    records={r["record_fingerprint"]:(t["key"],r) for t in versioned["timeline"] for r in t["versions"]}
    queries={(tuple(q["key"]),q["cutoff"]):q for q in versioned["queries"]}
    result=[]; seen=set(); seen_pins=set()
    for row in rows:
        _fields(row,"source_id record_fingerprint cutoff content_bytes source_url metadata_published_at archive_at archive_url archive_index_sha256 time_precision limitation")
        for field in ("source_id","source_url","limitation"):
            _require(type(row[field]) is str and 0<len(row[field].strip())<=2048 and
                     row[field]==row[field].strip() and all(ord(c)>=32 for c in row[field]),"invalid audit text")
        _require(row["source_url"].startswith("https://") or
                 scope=="SYNTHETIC_FIXTURE" and row["source_url"].startswith("urn:synthetic:"),"invalid inert source locator")
        _require(row["source_id"] not in seen,"duplicate audit source");seen.add(row["source_id"])
        pin=_digest(row["record_fingerprint"])
        _require(pin in records and pin not in seen_pins,"invalid or duplicate audit record pin");seen_pins.add(pin)
        key,r=records[pin]
        _require(row["content_bytes"] is None or type(row["content_bytes"]) is int and row["content_bytes"]>0,"invalid source byte count")
        _require(row["time_precision"] in ("EXACT_TIMESTAMP","SECOND","DATE_ONLY","UNKNOWN"),"invalid source time precision")
        for field in ("metadata_published_at","archive_at"):
            if row[field] is not None:_past(row[field],as_of)
        if row["archive_at"] is None:
            _require(row["archive_url"] is None and row["archive_index_sha256"] is None,"orphan archive metadata")
        else:
            _require(type(row["archive_url"]) is str and row["archive_url"].startswith("https://") and
                     r["evidence_ref"]==row["archive_url"]+"#archive-bounded-availability", "archive locator not bound to record")
            _digest(row["archive_index_sha256"])
            _require(row["source_url"].startswith("https://") and row["archive_url"].endswith(row["source_url"]) or
                     scope=="SYNTHETIC_FIXTURE","archive URL/source mismatch")
            if row["time_precision"]=="SECOND":
                _require(utc(row["archive_at"]).microsecond==0,"second precision archive timestamp must align")
            if scope=="HISTORICAL_REVIEW_ONLY":
                # Current historical audit is explicitly Wayback id_ replay.
                # A caller cannot attach a different earlier instant to an
                # unchanged replay locator and use that conflicting metadata.
                match=re.fullmatch(r"https://web[.]archive[.]org/web/(\d{14})id_/(https://[^\s]+)",row["archive_url"])
                _require(match is not None and match.group(2)==row["source_url"] and
                         row["time_precision"]=="SECOND","historical archive requires exact Wayback replay locator")
                capture=datetime.strptime(match.group(1),"%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                _require(capture==utc(row["archive_at"]),"archive capture instant conflicts with replay locator")
            _require(row["time_precision"] in ("EXACT_TIMESTAMP","SECOND") and r["first_seen_at"] is not None and
                     r["published_at"] is None and r["availability_status"]=="UNKNOWN" and
                     max(utc(r["event_time"]),utc(r["valid_time"]))<=utc(row["archive_at"])<=utc(r["first_seen_at"]),
                     "archive bound must retain separate literal availability")
        cutoff=utc(row["cutoff"])
        _require(cutoff<=as_of,"future audit cutoff")
        q=queries.get((tuple(key),cutoff.isoformat(timespec="microseconds").replace("+00:00","Z")))
        _require(q is not None,"audit cutoff must match explicit query")
        decisions={}
        for mode in MODES:
            m=q["queries"][mode]; selected=m["record"]
            same=selected is not None and VersionRecord(**selected).fingerprint==pin
            eligible=bool(same and m["eligible_for_as_of"] and row["content_bytes"] is not None)
            if eligible:reason="DECLARED_PRE_CUTOFF_VERSION"
            elif mode=="LATEST_REVISED":reason="SENSITIVITY_ONLY"
            elif selected is not None and not same:reason="DIFFERENT_VERSION_SELECTED"
            elif same:reason="SOURCE_BYTE_COUNT_UNKNOWN"
            elif mode=="AS_PUBLISHED" and r["availability_status"]!="VERIFIED":reason="PUBLICATION_NOT_VERIFIED"
            else:
                stamp=r["published_at"] if mode=="AS_PUBLISHED" else r["first_seen_at"]
                reason="TIMESTAMP_UNKNOWN" if stamp is None else ("AT_OR_AFTER_CUTOFF" if utc(stamp)>=cutoff else m["reason"])
            decisions[mode]={"eligible_declared":eligible,"reason":reason,
                             "selected_version":None if selected is None else selected["revision_id"],
                             "value":r["value"] if eligible else None}
        result.append({**row,"key":key,"revision_id":r["revision_id"],"content_sha256":r["content_hash"],
                       "content_sha_short":r["content_hash"][:12],"availability_status":r["availability_status"],
                       "published_at":r["published_at"],"observed_at":r["first_seen_at"],
                       "decisions":decisions,"externally_authenticated":False})
    archive_keys=[(tuple(r["key"]),utc(r["archive_at"])) for r in result if r["archive_at"] is not None]
    _require(len(set(archive_keys))==len(archive_keys),"ambiguous archive order")
    def archive_pre_cutoff(r,cutoff):
        if r["archive_at"] is None:return False
        t=utc(r["archive_at"])
        return t+timedelta(seconds=1)<=cutoff if r["time_precision"]=="SECOND" else t<cutoff
    for row in result:
        cutoff=utc(row["cutoff"])
        eligible=[r for r in result if r["key"]==row["key"] and r["archive_at"] is not None
                  and r["content_bytes"] is not None and archive_pre_cutoff(r,cutoff)]
        selected=max(eligible,key=lambda r:utc(r["archive_at"]),default=None)
        same=selected is not None and selected["record_fingerprint"]==row["record_fingerprint"]
        # Conservative bound is not a literal release timestamp. Never feed these
        # decisions back into VersionStore or forecast/maturity contracts.
        row["decisions"]["AS_PUBLIC_BY_ARCHIVE_BOUND"]={
            "eligible_declared":same,"reason":"DECLARED_ARCHIVE_PRE_CUTOFF" if same else
                ("ARCHIVE_UNKNOWN" if row["archive_at"] is None else
                 "AT_OR_AFTER_CUTOFF" if not archive_pre_cutoff(row,cutoff) else
                 "SOURCE_BYTE_COUNT_UNKNOWN" if row["content_bytes"] is None else "DIFFERENT_VERSION_SELECTED"),
            "selected_version":None if selected is None else selected["revision_id"],
            "value":records[row["record_fingerprint"]][1]["value"] if same else None}
    counts={m:sum(r["decisions"][m]["eligible_declared"] for r in result) for m in ("AS_PUBLISHED","AS_OBSERVED","AS_PUBLIC_BY_ARCHIVE_BOUND")}
    return {"scope":scope,"denominator":4,"declared_strict_counts":counts,
            "independently_authenticated_strict_count":0,"rows":result,
            "note":"Declared record eligibility only; external provenance not authenticated; no estimate from proxy or missing bytes."}


def _p1600_delayed_display(ensemble, benchmark):
    views=[]
    for view in ensemble["views"]:
        matured={e["label"]["prediction_id"] for e in view["events"]
                 if e["kind"]=="RECEIVE" and e["disposition"]=="FIRST_OBSERVED"}
        predictions=[]
        for e in view["events"]:
            if e["kind"]!="PREDICT":continue
            pr=e["prediction"]; p=pr["issued_probabilities"]; base=p["C"]
            predictions.append({"prediction_id":pr["prediction_id"],"cutoff":pr["cutoff"],
                                "label_status":"MATURE_FIRST_OBSERVED" if pr["prediction_id"] in matured else "PENDING",
                                "p":p,"delta_vs_C":{a:v-base for a,v in p.items()}})
        scores=view["scores_first_observed"]["policy"];base=scores["C"]["brier"]
        views.append({"cutoff":view["cutoff"],"pending":view["pending"],"mature_ids":sorted(matured),
                      "predictions":predictions,"matched":view["scores_first_observed"]["matched"],
                      "brier_delta_vs_C":{a:None if base is None or v["brier"] is None else v["brier"]-base for a,v in scores.items()}})
    return {"scope":"SYNTHETIC_FIXTURE","views":views,
            "benchmark_complete_case":benchmark["report"]["complete_case"],
            "note":"Frozen issued probabilities, first matured labels only, no new issuance or performance claim."}


def project_research_evidence(body):
    _require(type(body) is dict,"invalid research bundle fields")
    _fields(body,"schema as_of versioned ensemble benchmark worksheet source_receipts" + (" source_audit" if "source_audit" in body else ""))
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
    if "source_audit" in body:
        result["source_audit"]=_p1600_source_audit(body["source_audit"],result["versioned"],as_of)
        result["delayed_display"]=_p1600_delayed_display(result["ensemble"],result["benchmark"])
    return {**result,"projection_sha256":fingerprint(result)}

def project_versioned_evidence_view(body):
    """Read only the declared version timeline; not a full research bundle."""
    _fields(body,"schema as_of versioned source_receipts")
    _require(body["schema"]==VERSION_VIEW_SCHEMA,"unsupported versioned evidence view schema")
    as_of=utc(body["as_of"])
    _require(as_of<=datetime.now(timezone.utc),"future evidence snapshot")
    result={"schema":VERSION_VIEW_SCHEMA,"status":"PINNED_VERSIONED_VIEW_READ_ONLY_NOT_AUTHENTICATED",
            "as_of":body["as_of"],"source_receipts":_source_receipts(body["source_receipts"]),
            "versioned":_versions(body["versioned"],as_of),
            "available_sections":["versioned"],
            "unavailable_sections":["ensemble","benchmark","worksheet","source_audit","delayed_display"],
            "formal_gate_advanced":False,"probability":None,"probability_issued":False,
            "default_changed":False,"job_created":False}
    return {**result,"projection_sha256":fingerprint(result)}


def _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path, manifest_schema, project):
    digest=_digest(expected_manifest_sha256)
    mraw=_local_bytes(manifest_path,65536)
    _require(sha256(mraw).hexdigest()==digest,"manifest SHA mismatch")
    m=_json(mraw)
    _fields(m,"schema table_sha256 table_bytes")
    _require(m["schema"]==manifest_schema and type(m["table_bytes"]) is int and
             0<m["table_bytes"]<=LIMIT,"invalid research evidence manifest")
    raw=_local_bytes(table_path,LIMIT)
    _require(len(raw)==m["table_bytes"] and sha256(raw).hexdigest()==_digest(m["table_sha256"]),
             "research evidence SHA/size mismatch")
    result=project(_json(raw))
    return {**result,"manifest_sha256":digest,"table_sha256":m["table_sha256"]}


def read_research_evidence(manifest_path, expected_manifest_sha256, table_path):
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 MANIFEST, project_research_evidence)


def read_versioned_evidence_view(manifest_path, expected_manifest_sha256, table_path):
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 VERSION_VIEW_MANIFEST, project_versioned_evidence_view)



INTELLIGENCE_CASE_SCHEMA = "APE.IntelligenceCaseView.v1"
INTELLIGENCE_CASE_MANIFEST = "APE.IntelligenceCaseViewManifest.v1"


def _case_text(value):
    _require(type(value) is str and 0<len(value)<=2048 and value.strip() and
             not any(ord(c)<32 for c in value), "invalid intelligence case text")
    return value


def _case_probability(value):
    _require(value is None or (type(value) in (int,float) and 0<=value<=1),
             "invalid intelligence case probability")
    return value


def _case_latency(value):
    _require(value is None or (type(value) in (int,float) and math.isfinite(value) and value>=0),
             "invalid latency")


def _case_donor(branch, *, arm, model_probability, row, cutoff, target_start):
    _fields(branch,"status probability donors reason latency_ms evidence_sha256")
    _case_latency(branch["latency_ms"])
    if branch["evidence_sha256"] is not None:_digest(branch["evidence_sha256"])
    p=_case_probability(branch["probability"])
    _case_text(branch["reason"])
    donors=branch["donors"]
    _require(type(donors) is list and len(donors)<=128, "invalid donor list")
    _require(branch["status"] in ("NOT_RUN","APPLIED"), "invalid memory status")
    if branch["status"]=="NOT_RUN":
        _require(not donors and p==model_probability,"NOT_RUN must return the same fixed model")
    else:
        _require(donors and p is not None and model_probability is not None,
                 "APPLIED requires a fixed model, prediction and eligible donor")
        _digest(branch["evidence_sha256"])
    seen_ids=set();seen_events=set()
    for donor in donors:
        _fields(donor,"donor_id event_id domain split source_sha256 receipt_sha256 target_start target_end available_at")
        for field in ("donor_id","event_id","domain"):_case_text(donor[field])
        _digest(donor["source_sha256"]);_digest(donor["receipt_sha256"])
        _require(donor["split"]==row["split"],"donor split differs or is protected")
        _require(donor["donor_id"]!=row["case_id"] and donor["event_id"]!=row["event_id"],
                 "self donor refused")
        _require(donor["donor_id"] not in seen_ids and donor["event_id"] not in seen_events,
                 "duplicate donor")
        seen_ids.add(donor["donor_id"]);seen_events.add(donor["event_id"])
        own_domain=donor["domain"]==row["domain"]
        _require(own_domain==(arm=="C"),"donor domain does not match arm")
        start=utc(donor["target_start"]);end=utc(donor["target_end"]);available=utc(donor["available_at"])
        _require(start<end<=available<cutoff and end<=target_start,
                 "future, immature or overlapping donor")
    delta=None if branch["status"]=="NOT_RUN" or row["y"] is None else (p-row["y"])**2-(model_probability-row["y"])**2
    return {**branch, "prediction_changed": None if branch["status"]=="NOT_RUN" else p!=model_probability,
            "status_vi": "Chưa chạy Memory; trả lại B" if branch["status"]=="NOT_RUN" else "Có donor đã khai báo",
            "brier_delta_vs_B":delta,"adverse_vs_B":None if delta is None else delta>0,
            "adverse_vi":("Không đo được hiệu ứng Memory" if delta is None else
                          ("Memory xấu hơn B trên ca này" if delta>0 else "Memory không xấu hơn B trên ca này"))}


def _case_interval(value, p):
    if value is None:return None
    _fields(value,"lower upper method receipt_sha256")
    lo=_case_probability(value["lower"]);hi=_case_probability(value["upper"])
    _require(p is not None and lo is not None and hi is not None and lo<=p<=hi,
             "point interval lacks bound probability")
    _case_text(value["method"]);_digest(value["receipt_sha256"])
    return value


def _case_row(row, as_of, expected_split):
    _fields(row,("case_id event_id domain split source_ref source_sha256 model_id model_sha256 receipt_sha256 "
                 "issue cutoff target_start target_end fit_cutoff fold latency_ms p_raw p_model reason fallback "
                 "y label_available_at label_sha256 memory point_interval row_sha256"))
    _require(fingerprint({k:v for k,v in row.items() if k!="row_sha256"})==_digest(row["row_sha256"]),
             "intelligence case row pin mismatch")
    for field in ("case_id","event_id","domain","model_id","reason"):_case_text(row[field])
    _require(row["split"]==expected_split,"only declared fixture or DEV rows accepted")
    _digest(row["receipt_sha256"])
    if row["source_ref"] is None:
        _require(row["source_sha256"] is None,"source reference and hash must agree")
    else:
        _case_text(row["source_ref"]);_digest(row["source_sha256"])
    if row["model_sha256"] is not None:_digest(row["model_sha256"])
    cutoff=_past(row["cutoff"],as_of);issue=_past(row["issue"],as_of);start=_past(row["target_start"],as_of);end=_past(row["target_end"],as_of)
    _require(cutoff<=issue<=start<end,"invalid case target chronology")
    _require(type(row["fold"]) is int and row["fold"]>=1,"invalid fold")
    _case_latency(row["latency_ms"])
    fit=None if row["fit_cutoff"] is None else _past(row["fit_cutoff"],as_of)
    _require(fit is None or fit<=cutoff,"fit cutoff after prediction cutoff")
    raw=_case_probability(row["p_raw"]);model=_case_probability(row["p_model"])
    _require((raw is None)==(model is None),"missing raw or fixed model must remain UNKNOWN")
    if raw is not None:_digest(row["source_sha256"])
    if row["fallback"] is not None:
        _case_text(row["fallback"]);_require(model==raw,"fallback must preserve raw")
    elif model is not None:
        _digest(row["model_sha256"]);_require(fit is not None,"fixed model fit cutoff required")
    else:
        raise ValueError("UNKNOWN needs explicit fallback reason")
    y=row["y"]
    _require(y is None or (type(y) is int and y in (0,1)),"invalid historical label")
    if y is None:
        _require(row["label_available_at"] is None,"unknown label has no maturity timestamp")
        if row["label_sha256"] is not None:_digest(row["label_sha256"])
    else:
        label_time=_past(row["label_available_at"],as_of)
        _require(label_time>=end,"label available before target completes")
        _digest(row["label_sha256"])
    _fields(row["memory"],"C D")
    memory={arm:_case_donor(row["memory"][arm],arm=arm,model_probability=model,row=row,cutoff=cutoff,target_start=start)
            for arm in ("C","D")}
    interval=_case_interval(row["point_interval"],model)
    delta=None if raw is None or y is None else (model-y)**2-(raw-y)**2
    return {**row,"p_before":raw,"p_after":model,"memory":memory,"point_interval":interval,
            "point_uncertainty_vi": "Không có khoảng bất định xác suất điểm" if interval is None
                else "Khoảng xác suất điểm được cung cấp, chưa xác thực độc lập",
            "label_status":"UNKNOWN" if y is None else "OBSERVED_HISTORICAL",
            "status":"UNKNOWN" if raw is None else ("UNKNOWN_LABEL" if y is None else "HISTORICAL_COMPARISON"),
            "status_vi":"Thiếu xác suất; không suy thành 0" if raw is None else ("Nhãn UNKNOWN; không tính điểm" if y is None else "So sánh xác suất hồi cứu"),
            "brier_delta_B_minus_A":delta,
            "adverse":None if delta is None else delta>0,
            "adverse_vi":"Không đủ cặp xác suất/nhãn để tính" if delta is None else
                ("B xấu hơn A trên ca này" if delta>0 else "B không xấu hơn A trên ca này")}


def _case_score_uncertainty(values, rows, display_scope):
    _require(type(values) is list and len(values)<=128,"invalid score uncertainty summaries")
    models={r["model_id"] for r in rows}
    seen=set()
    for v in values:
        _fields(v,"model_id comparison status paired_n delta_brier ci_lower ci_upper method receipt_sha256")
        _case_text(v["model_id"]);_digest(v["receipt_sha256"])
        comparison=v["comparison"];_require(comparison in ("B-A","C-B","D-B"),"invalid score comparison")
        key=(v["model_id"],comparison)
        _require(v["model_id"] in models and key not in seen,"unknown or duplicate score comparison")
        seen.add(key)
        _require(v["status"] in ("MEASURED_EXPLORATORY","NOT_RUN"),"invalid score comparison status")
        # Rows may be an excerpt of the aggregate cohort. A supplied summary
        # cannot contradict same-model observed cases actually displayed.
        paired=[r for r in rows if r["model_id"]==v["model_id"] and r["y"] is not None
                and r["p_before"] is not None and r["p_after"] is not None]
        arm=None if comparison=="B-A" else comparison[0]
        measured_branch=arm is None or any(r["memory"][arm]["status"]=="APPLIED" for r in paired)
        if v["status"]=="NOT_RUN":
            _require(arm is not None and not measured_branch and
                     all(v[k] is None for k in ("paired_n","delta_brier","ci_lower","ci_upper","method")),
                     "NOT_RUN contradicts displayed measured branch or contains measured values")
            continue
        n=v["paired_n"]
        _require(type(n) is int and n>0 and n>=len(paired),"invalid score case count")
        _require(display_scope!="COMPLETE" or n==len(paired),"complete display score count mismatch")
        delta=v["delta_brier"]
        _require(type(delta) in (int,float) and -1<=delta<=1,"invalid score delta")
        if display_scope=="COMPLETE" or n==len(paired):
            _require(measured_branch,"measured memory summary has no measured branch in covered cases")
            # In a genuinely measured aggregate, fallback rows are included
            # as mechanical B copies; they are never evidence of Memory benefit.
            displayed_delta=fsum(
                r["brier_delta_B_minus_A"] if arm is None else
                (r["memory"][arm]["probability"]-r["y"])**2-(r["p_after"]-r["y"])**2
                for r in paired)/n
            _require(math.isclose(delta,displayed_delta,rel_tol=1e-12,abs_tol=1e-12),
                     "covered score delta contradicts displayed cases")
        lo=v["ci_lower"];hi=v["ci_upper"]
        if lo is None or hi is None:
            _require(lo is None and hi is None and v["method"] is None,"partial score interval")
        else:
            _require(type(lo) in (int,float) and type(hi) in (int,float) and -1<=lo<=hi<=1,
                     "invalid Brier difference interval")
            _case_text(v["method"])
    return values


def project_intelligence_case_view(body):
    """Read caller-bound historical DEV/fixture comparisons only; no evaluator."""
    _fields(body,"schema scope as_of cohort_sha256 display_scope rows score_uncertainty")
    _require(body["display_scope"] in ("EXCERPT","COMPLETE"),"invalid historical display scope")
    _require(body["schema"]==INTELLIGENCE_CASE_SCHEMA,"unsupported intelligence case view")
    scopes={"SYNTHETIC_FIXTURE":"FIXTURE","PUBLIC_DEV_EXPLORATORY":"DEV"}
    _require(type(body["scope"]) is str and body["scope"] in scopes,"protected or unsupported scope")
    as_of=utc(body["as_of"])
    _require(as_of<=datetime.now(timezone.utc),"future intelligence snapshot")
    _digest(body["cohort_sha256"])
    _require(type(body["rows"]) is list and 0<len(body["rows"])<=10000,"invalid intelligence case rows")
    rows=[_case_row(r,as_of,scopes[body["scope"]]) for r in body["rows"]]
    _require(len({r["case_id"] for r in rows})==len(rows),"duplicate case ID")
    _require(len({(r["event_id"],r["model_id"],utc(r["cutoff"])) for r in rows})==len(rows),
             "duplicate case/model/cutoff")
    scores=_case_score_uncertainty(body["score_uncertainty"],rows,body["display_scope"])
    scope_vi="DỮ LIỆU GIẢ LẬP — KHÔNG PHẢI KẾT QUẢ THỰC" if body["scope"]=="SYNTHETIC_FIXTURE" else "DEV HỒI CỨU KHAI BÁO — CHỈ KHÁM PHÁ"
    result={"schema":INTELLIGENCE_CASE_SCHEMA,"status":"PINNED_INTELLIGENCE_CASE_VIEW_READ_ONLY_NOT_AUTHENTICATED",
            "scope":body["scope"],"scope_vi":scope_vi,"as_of":body["as_of"],"cohort_sha256":body["cohort_sha256"],
            "rows":rows,"display_scope":body["display_scope"],
            "display_scope_vi":"Trích đoạn ca; điểm tổng hợp có thể bao phủ nhiều ca hơn" if body["display_scope"]=="EXCERPT" else "Bảng ca đầy đủ theo khai báo của receipt",
            "score_uncertainty":scores,
            "score_uncertainty_vi":("Khoảng Brier tổng hợp của mô hình do receipt cung cấp; không phải khoảng xác suất từng ca"
                 if any(v["ci_lower"] is not None for v in scores) else "Không có khoảng Brier tổng hợp do receipt cung cấp"),
            "note_vi":"Chỉ đọc artefact đã ghim SHA. Không chứng thực nguồn, không dự báo mới, không thay mặc định; sai khác Brier từng ca là mô tả hồi cứu.",
            "formal_gate_advanced":False,"probability_issued":False,"default_changed":False,"job_created":False}
    return {**result,"projection_sha256":fingerprint(result)}


def read_intelligence_case_view(manifest_path, expected_manifest_sha256, table_path):
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 INTELLIGENCE_CASE_MANIFEST, project_intelligence_case_view)


def _month(value):
    _require(type(value) is str and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value) is not None,
             "invalid monthly vintage coordinate")
    year, month = map(int, value.split("-"))
    _require(year > 0, "invalid monthly vintage year")
    return year * 12 + month - 1


def project_release_label_sensitivity_view(body, expected_cohort_sha256):
    """Historical, complete-case diagnostic for one frozen monthly cohort.

    The second independent caller pin binds target coordinates, release meanings,
    selected probabilities and labels together, not merely the enclosing table.
    It attests caller-supplied bytes only; no publication or maturity inference.
    """
    _fields(body,"schema scope as_of cohort source_receipts")
    _require(body["schema"]==LABEL_VIEW_SCHEMA and body["scope"]=="HISTORICAL_RESEARCH_ONLY",
             "unsupported historical label sensitivity scope")
    as_of=utc(body["as_of"])
    _require(as_of<=datetime.now(timezone.utc),"future evidence snapshot")
    limit=as_of.year*12+as_of.month-1
    cohort=body["cohort"]
    _fields(cohort,"source_rows_sha256 event_definition primary_release alternate_releases rows")
    pin=_digest(expected_cohort_sha256)
    _require(fingerprint(cohort)==pin,"independent frozen cohort pin mismatch")
    source_pin=_digest(cohort["source_rows_sha256"])
    receipts=_source_receipts(body["source_receipts"])
    _require(any(r["artifact_sha256"]==source_pin for r in receipts),"frozen row source receipt missing")
    _require(type(cohort["event_definition"]) is str and 0<len(cohort["event_definition"].strip())<=2048,
             "event definition required")
    primary=cohort["primary_release"]
    _require(primary=="FIRST_SCHEDULED","primary release must be first scheduled")
    alternatives=cohort["alternate_releases"]
    _fields(alternatives,"THIRD_SCHEDULED FIXED_VINTAGE")
    _require(alternatives["THIRD_SCHEDULED"]=="THIRD_SCHEDULED","third release semantics mismatch")
    fixed_month=_month(alternatives["FIXED_VINTAGE"])
    _require(fixed_month<=limit,"future fixed vintage coordinate")
    releases=(primary,"THIRD_SCHEDULED","FIXED_VINTAGE")
    rows=cohort["rows"]
    _require(type(rows) is list and 0<len(rows)<=10000,"nonempty bounded complete cohort required")
    targets=[]
    for row in rows:
        _fields(row,"target_month origin_month p labels")
        target=_month(row["target_month"])
        _require(_month(row["origin_month"])<target,"origin must precede target month")
        targets.append(target)
        _fields(row["p"],"baseline candidate")
        _require(all(type(p) in (int,float) and 0<=p<=1 for p in row["p"].values()),"invalid frozen probability")
        _fields(row["labels"]," ".join(releases))
        expected=(target+1,target+3,fixed_month)
        _require(expected[1]<fixed_month<=limit,"fixed vintage must follow third release")
        for release, vintage in zip(releases,expected):
            label=row["labels"][release]
            _fields(label,"vintage_month y")
            _require(_month(label["vintage_month"])==vintage<=limit,"release vintage coordinate mismatch or future month")
            _require(type(label["y"]) is int and label["y"] in (0,1),"complete binary labels required")
    _require(targets==sorted(set(targets)),"duplicate or unordered target month")
    baseline=[r["p"]["baseline"] for r in rows]
    candidate=[r["p"]["candidate"] for r in rows]
    ys={k:[r["labels"][k]["y"] for r in rows] for k in releases}
    primary_y=ys[primary]
    summary={}
    for release in releases:
        y=ys[release]
        b,c=binary_brier(baseline,y),binary_brier(candidate,y)
        contributions=[-2*(pc-pb)*(yi-y0) for pb,pc,yi,y0 in zip(baseline,candidate,y,primary_y)]
        summary[release]={"role":"PRIMARY_TARGET" if release==primary else "LABEL_SENSITIVITY_ONLY",
            "matched":len(rows),"positive":sum(y),"flips_from_primary":sum(a!=b for a,b in zip(y,primary_y)),
            "brier_baseline":b,"brier_candidate":c,"paired_gap_candidate_minus_baseline":c-b,
            "paired_gap_shift_from_primary":fsum(contributions)/len(rows),
            "flip_attribution":[{"target_month":row["target_month"],"gap_shift":v} for row,yi,y0,v in zip(rows,y,primary_y,contributions) if yi!=y0]}
    result={"schema":LABEL_VIEW_SCHEMA,"scope":body["scope"],"as_of":body["as_of"],
        "status":"PINNED_HISTORICAL_LABEL_SENSITIVITY_READ_ONLY_NOT_AUTHENTICATED",
        "cohort_sha256":pin,"source_receipts":receipts,"cohort":cohort,"scores":summary,
        "availability_basis":"MONTHLY_VINTAGE_COORDINATES_ONLY_NOT_PUBLICATION_OR_LABEL_MATURITY",
        "independently_authenticated_records":0,"probability":None,"probability_issued":False,
        "formal_gate_advanced":False,"default_changed":False,"job_created":False,
        "note":"Same frozen probabilities for all labels. Alternate labels are retrospective sensitivity, not new predictions or prospective score; no inference or acceptance."}
    return {**result,"projection_sha256":fingerprint(result)}


def read_release_label_sensitivity_view(manifest_path, expected_manifest_sha256, table_path, expected_cohort_sha256):
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 LABEL_VIEW_MANIFEST, lambda body:project_release_label_sensitivity_view(body,expected_cohort_sha256))


# Narrow historical distribution reader. All provenance is caller-declared.
QUANTILE_VIEW_SCHEMA = "APE.HistoricalQuantileView.v1"
QUANTILE_VIEW_MANIFEST = "APE.HistoricalQuantileViewManifest.v1"
_QUANTILE_LEVELS = tuple(map(Decimal, (
    ".01", ".025", ".05", ".10", ".15", ".20", ".25", ".30", ".35", ".40",
    ".45", ".50", ".55", ".60", ".65", ".70", ".75", ".80", ".85", ".90",
    ".95", ".975", ".99")))
_QUANTILE_ARCHIVE = "european-modelling-hubs/covid19-forecast-hub-europe_archive"
_QUANTILE_MODEL = "EuroCOVIDhub-ensemble"
_QUANTILE_TARGET = "2 wk ahead inc death"
_QUANTILE_COLUMNS = ["forecast_date", "target", "target_end_date",
                     "location", "type", "quantile", "value"]


def _quantile_date(value):
    _require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value),
             "canonical date required")
    return date.fromisoformat(value)


def _quantile_number(value):
    # Finite bounded decimal token; no binary float or implicit rounding.
    _require(type(value) is str and len(value) <= 64 and re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?", value),
        "invalid decimal quantile token")
    n = Decimal(value)
    _require(n.is_finite() and n >= 0, "nonfinite or negative quantile")
    return n


def _historical_quantile_gt_bracket(grid, threshold):
    gt = [q for q in _QUANTILE_LEVELS if grid[q] > threshold]
    le = [q for q in _QUANTILE_LEVELS if grid[q] <= threshold]
    return {"lower": str(Decimal(1) - min(gt) if gt else Decimal(0)),
            "lower_inclusive": not bool(gt),
            "upper": str(Decimal(1) - max(le) if le else Decimal(1)),
            "upper_inclusive": True, "exact_probability": None}


def project_historical_quantile_view(body, raw_bytes):
    """One declared archived CSV case; conditional grid bracket, not issued p.

    Source identity/chronology is a caller-bound proxy. The CSV has no model
    column. Exact URL, commit, blob and bytes are consistency checks, not
    independent proof that the archive was publicly available before cutoff.
    """
    _fields(body, "schema scope as_of source case query")
    _require(body["schema"] == QUANTILE_VIEW_SCHEMA and
             body["scope"] == "HISTORICAL_RESEARCH_ONLY", "unsupported quantile scope")
    as_of = utc(body["as_of"])
    _require(as_of <= datetime.now(timezone.utc), "future as-of")
    source, case, query = body["source"], body["case"], body["query"]
    _fields(source, "provider archive model license commit git_blob raw_sha256 raw_bytes "
            "source_url selected_commit_author_at selected_commit_committed_at "
            "observed_receipt_at availability_basis evidence_ref_sha256")
    _fields(case, "origin country target target_start target_end horizon unit")
    _fields(query, "comparator threshold cutoff")
    _require(source["provider"] == "European COVID-19 Forecast Hub" and
             source["archive"] == _QUANTILE_ARCHIVE and source["model"] == _QUANTILE_MODEL
             and source["license"] == "CC-BY-4.0" and
             source["availability_basis"] == "ARCHIVE_COMMIT_TIME_PROXY",
             "unsupported or unknown source provenance")
    for k in ("commit", "git_blob"):
        _require(type(source[k]) is str and re.fullmatch(r"[0-9a-f]{40}", source[k]),
                 "invalid git object pin")
    _digest(source["evidence_ref_sha256"])
    _require(type(raw_bytes) is bytes and type(source["raw_bytes"]) is int and
             0 < len(raw_bytes) == source["raw_bytes"] <= LIMIT and
             sha256(raw_bytes).hexdigest() == _digest(source["raw_sha256"]) and
             sha1(b"blob " + str(len(raw_bytes)).encode("ascii") + b"\0" + raw_bytes).hexdigest()
             == source["git_blob"], "raw forecast pin/size mismatch")
    origin = _quantile_date(case["origin"])
    start, end = _quantile_date(case["target_start"]), _quantile_date(case["target_end"])
    _require(origin.weekday() == 0 and start == origin + timedelta(days=6) and
             end == origin + timedelta(days=12) and type(case["horizon"]) is int and
             case["horizon"] == 2 and case["target"] == _QUANTILE_TARGET and
             case["unit"] == "reported_weekly_deaths_count" and
             type(case["country"]) is str and re.fullmatch(r"[A-Z]{2}", case["country"]),
             "unsupported historical case definition")
    expected_url = ("https://raw.githubusercontent.com/" + _QUANTILE_ARCHIVE + "/" +
                    source["commit"] + "/data-processed/" + _QUANTILE_MODEL + "/" +
                    case["origin"] + "-" + _QUANTILE_MODEL + ".csv")
    _require(source["source_url"] == expected_url, "source URL/case mismatch")
    author = utc(source["selected_commit_author_at"])
    committed = utc(source["selected_commit_committed_at"])
    seen, cutoff = utc(source["observed_receipt_at"]), utc(query["cutoff"])
    origin_at = datetime.combine(origin, time.min, timezone.utc)
    start_at = datetime.combine(start, time.min, timezone.utc)
    end_exclusive = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
    _require(origin_at <= author < cutoff <= start_at and origin_at <= committed < cutoff
             and max(author, committed) <= seen <= as_of and end_exclusive <= as_of,
             "invalid historical chronology")
    _require(query["comparator"] == "GT" and type(query["threshold"]) is int and
             query["threshold"] >= 0, "unsupported finite count threshold")
    threshold = Decimal(query["threshold"])
    reader = csv.DictReader(io.StringIO(raw_bytes.decode("utf-8"), newline=""), strict=True)
    _require(reader.fieldnames == _QUANTILE_COLUMNS, "invalid forecast CSV header")
    selected = {}
    rows_seen = 0
    case_seen = False
    for row in reader:
        rows_seen += 1
        _require(None not in row and all(type(row[k]) is str and row[k] for k in _QUANTILE_COLUMNS)
                 and row["forecast_date"] == case["origin"] and
                 re.fullmatch(r"[A-Z]{2}", row["location"]) and
                 row["type"] in ("point", "quantile"), "invalid or mixed-origin forecast row")
        _quantile_date(row["target_end_date"])
        if row["location"] != case["country"] or row["target"] != case["target"]:
            continue
        _require(row["target_end_date"] == case["target_end"], "forecast target end mismatch")
        case_seen = True
        if row["type"] != "quantile":
            continue
        q, value = _quantile_number(row["quantile"]), _quantile_number(row["value"])
        _require(q in _QUANTILE_LEVELS and q not in selected, "unexpected or duplicate quantile")
        selected[q] = value
    _require(rows_seen > 0, "empty forecast source")
    quantiles = bracket = None
    if case_seen:
        _require(set(selected) == set(_QUANTILE_LEVELS), "missing quantile levels")
        values = [selected[q] for q in _QUANTILE_LEVELS]
        _require(values == sorted(values), "crossed quantiles")
        quantiles = [{"q": str(q), "value": str(v)} for q, v in zip(_QUANTILE_LEVELS, values)]
        bracket = _historical_quantile_gt_bracket(selected, threshold)
    result = {"schema": QUANTILE_VIEW_SCHEMA, "scope": body["scope"], "as_of": body["as_of"],
              "status": "PINNED_HISTORICAL_QUANTILES" if selected else "UNKNOWN_CASE_NOT_FOUND",
              "source": source, "case": case, "query": query, "quantiles": quantiles,
              "probability_bracket": bracket, "availability_status": "PROXY",
              "eligible_for_strict_pit": False,
              "source_authentication": "CALLER_DECLARED_NOT_AUTHENTICATED",
              "limitations": ("Conditional only on the archived generalized-inverse quantile grid; "
                              "producer rounding/convention may limit interpretation. "
                              "The source commit chronology is a proxy, not an independently "
                              "verified publication timestamp. No clinical or current forecast."),
              "formal_gate_advanced": False, "probability": None, "probability_issued": False,
              "default_changed": False, "job_created": False}
    return {**result, "projection_sha256": fingerprint(result)}


def read_historical_quantile_view(manifest_path, expected_manifest_sha256, table_path, raw_path):
    """Verify pinned metadata first, then read the single local raw file once."""
    def project(body):
        try:
            return project_historical_quantile_view(body, _local_bytes(raw_path, LIMIT))
        except csv.Error as exc:
            raise ValueError("malformed forecast CSV") from exc
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 QUANTILE_VIEW_MANIFEST, project)


# Question projection only over an already verified pinned historical parent.
QUANTILE_QUESTION_SCHEMA = "APE.HistoricalQuantileQuestionView.v1"
_QUANTILE_QUESTION_SHORT = (
    r"xác suất số ca tử vong báo cáo (?:lớn hơn|vượt|trên) "
    r"(?P<threshold>[0-9]+)(?: ca)? là bao nhiêu\??")
_QUANTILE_QUESTION_FULL = (
    r"theo eurocovidhub-ensemble, kỳ (?P<origin>[0-9]{4}-[0-9]{2}-[0-9]{2}), "
    r"quốc gia (?P<country>[a-z]{2}), tuần kết thúc "
    r"(?P<end>[0-9]{4}-[0-9]{2}-[0-9]{2}), " + _QUANTILE_QUESTION_SHORT)
_QUANTILE_PROMPT = "Xác suất số ca tử vong báo cáo lớn hơn 150 là bao nhiêu?"


def project_historical_quantile_question(parent, utterance):
    return _project_attached_quantile_question(parent, utterance, flusight=False)


def _project_attached_quantile_question(parent, utterance, *, flusight):
    """Read-only query of an atomic parent; cannot select another case or source.

    Callers must obtain parent from read_historical_quantile_view, not an
    arbitrary resealed result. Integrity validation here is not source
    authentication. No new raw read, job or probability issuance.
    """
    _require(type(parent) is dict and parent.get("schema") == (FLUSIGHT_VIEW_SCHEMA if flusight else QUANTILE_VIEW_SCHEMA),
             "historical quantile parent required")
    _fields(parent, "schema scope as_of status source case query quantiles probability_bracket "
            "availability_status eligible_for_strict_pit source_authentication limitations "
            "formal_gate_advanced probability probability_issued default_changed job_created "
            "projection_sha256 manifest_sha256 table_sha256")
    parent_sha = _digest(parent["projection_sha256"])
    snapshot = {k:v for k,v in parent.items() if k not in
                ("projection_sha256", "manifest_sha256", "table_sha256")}
    _require(fingerprint(snapshot) == parent_sha and parent["scope"] == "HISTORICAL_RESEARCH_ONLY"
             and parent["availability_status"] == "PROXY"
             and parent["eligible_for_strict_pit"] is False
             and parent["source_authentication"] == "CALLER_DECLARED_NOT_AUTHENTICATED"
             and parent["probability"] is None and parent["probability_issued"] is False
             and parent["job_created"] is False and parent["default_changed"] is False
             and parent["formal_gate_advanced"] is False,
             "invalid historical quantile parent")
    _digest(parent["manifest_sha256"])
    _digest(parent["table_sha256"])
    _require(type(utterance) is str and len(utterance) <= 1200,
             "bounded historical question required")
    # Exact original text in the receipt. Only NFC, case and ordinary spaces
    # are normalized for an anchored grammar; no arbitrary semantic extraction.
    text = re.sub(r" +", " ", unicodedata.normalize("NFC", utterance).casefold().strip(" "))
    full = re.fullmatch(_FLUSIGHT_FULL if flusight else _QUANTILE_QUESTION_FULL, text)
    short = re.fullmatch(_FLUSIGHT_SHORT if flusight else _QUANTILE_QUESTION_SHORT, text)
    match = full or short
    status, reason = "CLARIFY", "UNSUPPORTED_HISTORICAL_QUESTION"
    query = bracket = None
    case = parent["case"]
    prompt = "" if flusight else (f"Theo {_QUANTILE_MODEL}, kỳ {case['origin']}, quốc gia {case['country']}, "
              f"tuần kết thúc {case['target_end']}, xác suất số ca tử vong báo cáo "
              "lớn hơn 150 là bao nhiêu?")
    if flusight:
        prompt = (f"Theo {_FLUSIGHT_MODEL}, kỳ {case['reference_date']}, mã địa điểm {case['location']}, "
                  f"tuần kết thúc {case['target_end_date']}, xác suất số ca nhập viện do cúm "
                  "đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?")
    coords = (case["reference_date"],case["location"],case["target_end_date"]) if flusight else (case["origin"],case["country"],case["target_end"])
    short_prompt = _FLUSIGHT_PROMPT if flusight else _QUANTILE_PROMPT
    if match:
        if full and (full["origin"], full["country"].upper(), full["end"]) != coords:
            status, reason = "ABSTAIN", "ATTACHED_CASE_MISMATCH"
        elif parent["status"] == "UNKNOWN_CASE_NOT_FOUND":
            status, reason = "ABSTAIN", "UNKNOWN_CASE_NOT_FOUND"
        else:
            _require(parent["status"] == "PINNED_HISTORICAL_QUANTILES"
                     and type(parent["quantiles"]) is list and len(parent["quantiles"]) == len(_QUANTILE_LEVELS),
                     "valid atomic quantiles required")
            grid = {}
            for row in parent["quantiles"]:
                _fields(row, "q value")
                q, v = _quantile_number(row["q"]), _quantile_number(row["value"])
                _require(q in _QUANTILE_LEVELS and q not in grid, "invalid parent quantile grid")
                grid[q] = v
            values = [grid[q] for q in _QUANTILE_LEVELS]
            _require(values == sorted(values), "crossed parent quantile grid")
            threshold = int(match["threshold"])
            query = {"comparator":"GT", "threshold":threshold, "cutoff":parent["query"]["cutoff"]}
            bracket = _historical_quantile_gt_bracket(grid, Decimal(threshold))
            status, reason = "HISTORICAL_QUANTILE_ANSWER", None
    if bracket is not None:
        left = "[" if bracket["lower_inclusive"] else "("
        answer_vi = (f"Khoảng xác suất điều kiện theo lưới lưu trữ: "
                     f"{left}{bracket['lower']}, {bracket['upper']}]. "
                     "Không phải xác suất điểm hoặc dự báo mới.")
    elif reason == "ATTACHED_CASE_MISMATCH":
        answer_vi = "Câu hỏi không khớp case lịch sử đã gắn; không tra cứu case khác."
    elif reason == "UNKNOWN_CASE_NOT_FOUND":
        answer_vi = "Không có lưới phân vị cho case đã gắn; chưa thể trả khoảng."
    else:
        answer_vi = "Chỉ hỗ trợ ngưỡng lớn hơn/vượt/trên, ví dụ: " + short_prompt
    result = {"schema":FLUSIGHT_QUESTION_SCHEMA if flusight else QUANTILE_QUESTION_SCHEMA, "scope":parent["scope"], "as_of":parent["as_of"],
              "status":status, "reason":reason, "utterance":utterance,
              "utterance_sha256":sha256(utterance.encode("utf-8")).hexdigest(),
              "parent_projection_sha256":parent_sha, "manifest_sha256":parent["manifest_sha256"],
              "table_sha256":parent["table_sha256"], "source":dict(parent["source"]), "case":dict(case),
              "parent_threshold":parent["query"]["threshold"],
              "cutoff":parent["query"]["cutoff"], "query":query, "probability_bracket":bracket,
              "supported_prompt_vi":prompt, "short_prompt_vi":short_prompt, "answer_vi":answer_vi,
              "availability_status":"PROXY", "eligible_for_strict_pit":False,
              "source_authentication":"CALLER_DECLARED_NOT_AUTHENTICATED",
              "limitations":parent["limitations"], "formal_gate_advanced":False,
              "probability":None, "probability_issued":False, "default_changed":False,
              "job_created":False}
    return {**result, "projection_sha256":fingerprint(result)}


FLUSIGHT_VIEW_SCHEMA = "APE.FluSightHistoricalQuantileView.v1"
FLUSIGHT_VIEW_MANIFEST = "APE.FluSightHistoricalQuantileViewManifest.v1"
FLUSIGHT_QUESTION_SCHEMA = "APE.FluSightHistoricalQuantileQuestionView.v1"
_FLUSIGHT_ARCHIVE = "cdcepi/FluSight-forecast-hub"
_FLUSIGHT_MODEL = "FluSight-ensemble"
_FLUSIGHT_TARGET = "wk inc flu hosp"
_FLUSIGHT_COLUMNS = ["reference_date", "location", "horizon", "target", "target_end_date",
                     "output_type", "output_type_id", "value"]
_FLUSIGHT_SHORT = (r"xác suất số ca nhập viện do cúm đã xác nhận báo cáo (?:lớn hơn|vượt|trên) "
                   r"(?P<threshold>[0-9]+)(?: ca)? là bao nhiêu\??")
_FLUSIGHT_FULL = (r"theo flusight-ensemble, kỳ (?P<origin>[0-9]{4}-[0-9]{2}-[0-9]{2}), "
                  r"mã địa điểm (?P<country>[0-9]{2}), tuần kết thúc "
                  r"(?P<end>[0-9]{4}-[0-9]{2}-[0-9]{2}), " + _FLUSIGHT_SHORT)
_FLUSIGHT_PROMPT = "Xác suất số ca nhập viện do cúm đã xác nhận báo cáo lớn hơn 100 là bao nhiêu?"


def project_flusight_quantile_view(body, raw_bytes):
    """Fixed FluSight h1 admissions adapter, not a general CSV registry."""
    _fields(body, "schema scope as_of source case query")
    _require(body["schema"] == FLUSIGHT_VIEW_SCHEMA and
             body["scope"] == "HISTORICAL_RESEARCH_ONLY", "unsupported FluSight scope")
    as_of = utc(body["as_of"])
    _require(as_of <= datetime.now(timezone.utc), "future as-of")
    source, case, query = body["source"], body["case"], body["query"]
    _fields(source, "provider archive model license commit git_blob raw_sha256 raw_bytes "
            "source_url selected_commit_author_at selected_commit_committed_at "
            "observed_receipt_at availability_basis evidence_ref_sha256")
    _fields(case, "reference_date location target target_start target_end_date horizon unit")
    _fields(query, "comparator threshold cutoff")
    _require(source["provider"] == "CDC FluSight Forecast Hub" and
             source["archive"] == _FLUSIGHT_ARCHIVE and source["model"] == _FLUSIGHT_MODEL
             and source["license"] == "CC-BY-4.0" and
             source["availability_basis"] == "ARCHIVE_COMMIT_TIME_PROXY",
             "unsupported or unknown FluSight provenance")
    for k in ("commit", "git_blob"):
        _require(type(source[k]) is str and re.fullmatch(r"[0-9a-f]{40}", source[k]),
                 "invalid git object pin")
    _digest(source["evidence_ref_sha256"])
    _require(type(raw_bytes) is bytes and type(source["raw_bytes"]) is int and
             0 < len(raw_bytes) == source["raw_bytes"] <= LIMIT and
             sha256(raw_bytes).hexdigest() == _digest(source["raw_sha256"]) and
             sha1(b"blob " + str(len(raw_bytes)).encode("ascii") + b"\0" + raw_bytes).hexdigest()
             == source["git_blob"], "raw forecast pin/size mismatch")
    ref = _quantile_date(case["reference_date"])
    start, end = _quantile_date(case["target_start"]), _quantile_date(case["target_end_date"])
    _require(ref.weekday() == 5 and start == ref + timedelta(days=1) and
             end == ref + timedelta(days=7) and type(case["horizon"]) is int and
             case["horizon"] == 1 and case["target"] == _FLUSIGHT_TARGET and
             case["unit"] == "confirmed_influenza_hospital_admissions_count" and
             type(case["location"]) is str and re.fullmatch(r"[0-9]{2}", case["location"]),
             "unsupported FluSight historical case")
    expected_url = ("https://raw.githubusercontent.com/" + _FLUSIGHT_ARCHIVE + "/" +
                    source["commit"] + "/model-output/" + _FLUSIGHT_MODEL + "/" +
                    case["reference_date"] + "-" + _FLUSIGHT_MODEL + ".csv")
    _require(source["source_url"] == expected_url, "FluSight source URL/case mismatch")
    author, committed = utc(source["selected_commit_author_at"]), utc(source["selected_commit_committed_at"])
    seen, cutoff = utc(source["observed_receipt_at"]), utc(query["cutoff"])
    start_at = datetime.combine(start, time.min, timezone.utc)
    end_exclusive = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
    _require(max(author, committed) < cutoff < start_at and max(author, committed) <= seen <= as_of
             and end_exclusive <= as_of, "invalid FluSight historical chronology")
    _require(query["comparator"] == "GT" and type(query["threshold"]) is int
             and query["threshold"] >= 0, "unsupported finite count threshold")
    reader = csv.DictReader(io.StringIO(raw_bytes.decode("utf-8"), newline=""), strict=True)
    _require(reader.fieldnames == _FLUSIGHT_COLUMNS, "invalid FluSight CSV header")
    selected = {}; rows_seen = 0; case_seen = False
    for row in reader:
        rows_seen += 1
        _require(None not in row and all(type(row[k]) is str and row[k] for k in _FLUSIGHT_COLUMNS)
                 and row["reference_date"] == case["reference_date"], "invalid or mixed reference row")
        if row["location"] != case["location"] or row["target"] != case["target"]:
            continue
        _require(re.fullmatch(r"(?:0|-?[1-9][0-9]*)", row["horizon"]),
                 "invalid native FluSight horizon coordinate")
        if row["horizon"] != "1":
            continue
        case_seen = True
        _require(row["target_end_date"] == case["target_end_date"] and row["output_type"] == "quantile",
                 "FluSight case target/output mismatch")
        q, value = _quantile_number(row["output_type_id"]), _quantile_number(row["value"])
        _require(q in _QUANTILE_LEVELS and q not in selected, "unexpected or duplicate quantile")
        selected[q] = value
    _require(rows_seen > 0, "empty forecast source")
    quantiles = bracket = None
    if case_seen:
        _require(set(selected) == set(_QUANTILE_LEVELS), "missing quantile levels")
        values = [selected[q] for q in _QUANTILE_LEVELS]
        _require(values == sorted(values), "crossed quantiles")
        quantiles = [{"q":str(q),"value":str(v)} for q,v in zip(_QUANTILE_LEVELS,values)]
        bracket = _historical_quantile_gt_bracket(selected, Decimal(query["threshold"]))
    result = {"schema":FLUSIGHT_VIEW_SCHEMA,"scope":body["scope"],"as_of":body["as_of"],
              "status":"PINNED_HISTORICAL_QUANTILES" if selected else "UNKNOWN_CASE_NOT_FOUND",
              "source":source,"case":case,"query":query,"quantiles":quantiles,"probability_bracket":bracket,
              "availability_status":"PROXY","eligible_for_strict_pit":False,
              "source_authentication":"CALLER_DECLARED_NOT_AUTHENTICATED",
              "limitations":("Conditional only on archived generalized-inverse FluSight quantile grid; "
                             "rounding/convention may limit interpretation. Commit chronology is not "
                             "independently verified publication. No clinical or current forecast."),
              "formal_gate_advanced":False,"probability":None,"probability_issued":False,
              "default_changed":False,"job_created":False}
    return {**result,"projection_sha256":fingerprint(result)}


def read_flusight_quantile_view(manifest_path, expected_manifest_sha256, table_path, raw_path):
    def project(body):
        try:
            return project_flusight_quantile_view(body, _local_bytes(raw_path, LIMIT))
        except csv.Error as exc:
            raise ValueError("malformed FluSight forecast CSV") from exc
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 FLUSIGHT_VIEW_MANIFEST, project)


def project_flusight_quantile_question(parent, utterance):
    return _project_attached_quantile_question(parent, utterance, flusight=True)

# Intelligence 3.1 extends the pinned historical reader, not the evaluator.
INTELLIGENCE31_SCHEMA = "APE.Intelligence31CaseView.v1"
INTELLIGENCE31_MANIFEST = "APE.Intelligence31CaseViewManifest.v1"


def _int31_candidate(value, raw, name):
    _fields(value,"status probability reason receipt_sha256")
    _case_text(value["reason"])
    p=_case_probability(value["probability"])
    status=value["status"]
    _require(status in ("NOT_RUN","HISTORICAL"),"invalid candidate status")
    if status=="NOT_RUN":
        _require(p is None and value["receipt_sha256"] is None,
                 "unrun candidate cannot have a probability")
    else:
        _require(p is not None and raw is not None,"historical candidate needs raw and probability")
        _digest(value["receipt_sha256"])
        if name=="E" and 0<raw<1:
            _require(p==raw,"E may only modify raw endpoints")
    return value


def _int31_row(row, as_of, split):
    _fields(row,"case source_vintage source_available_at E F alpha router row_sha256")
    _require(fingerprint({k:v for k,v in row.items() if k!="row_sha256"})==_digest(row["row_sha256"]),
             "Intelligence 3.1 row pin mismatch")
    case=_case_row(row["case"],as_of,split)
    cutoff=utc(case["cutoff"])
    if row["source_vintage"] is not None:_case_text(row["source_vintage"])
    if row["source_available_at"] is not None:
        _require(case["source_ref"] is not None and _past(row["source_available_at"],as_of)<=cutoff,
                 "source available after cutoff or without source")
    raw,model=case["p_before"],case["p_after"]
    e=_int31_candidate(row["E"],raw,"E")
    if e["status"]=="HISTORICAL" and raw in (0,1):
        # At an exact endpoint E must reuse the frozen B, or raw when B
        # explicitly fell back. A separately pinned receipt cannot invent E.
        endpoint=raw if case["fallback"] is not None else model
        _require(e["probability"]==endpoint,"E endpoint not bound to frozen B/raw fallback")
    f=_int31_candidate(row["F"],raw,"F")
    alpha=row["alpha"]
    if f["status"]=="NOT_RUN":
        _require(alpha is None,"unrun F must not invent alpha")
    else:
        _fields(alpha,"value fit_cutoff support_n reason receipt_sha256")
        a=_case_probability(alpha["value"])
        _require(a is not None and model is not None and type(alpha["support_n"]) is int and alpha["support_n"]>=0,
                 "invalid F alpha or support")
        _case_text(alpha["reason"]);_digest(alpha["receipt_sha256"])
        _require(_past(alpha["fit_cutoff"],as_of)<=cutoff,"alpha fitted after cutoff")
        _require(alpha["support_n"]>0 or a==0,"zero alpha support cannot imply nonzero weight")
        _require(a==0 or case["fallback"] is None,"nonzero F alpha requires fitted B")
        _require(math.isclose(f["probability"],raw+a*(model-raw),rel_tol=1e-12,abs_tol=1e-12),
                 "F inconsistent with frozen A/B/alpha")
    # B from the legacy reader may be a raw fallback. This is not a fitted B.
    b_status="NOT_RUN" if model is None or case["fallback"] is not None else "HISTORICAL"
    candidates={"A":{"status":"UNKNOWN" if raw is None else "HISTORICAL","probability":raw},
                "B":{"status":b_status,"probability":model if b_status=="HISTORICAL" else None,
                     "fallback_probability":model if b_status=="NOT_RUN" else None},
                "E":e,"F":f}
    router=row["router"]
    _fields(router,"status selected probability reason receipt_sha256")
    _case_text(router["reason"])
    p=_case_probability(router["probability"])
    status=router["status"];selected=router["selected"]
    _require(status in ("NOT_RUN","HISTORICAL_REPLAY","FALLBACK_RAW"),"invalid historical decision status")
    if status=="NOT_RUN":
        _require(selected is None and p is None and router["receipt_sha256"] is None,
                 "unrun decision cannot invent model or final probability")
    else:
        _require(type(selected) is str and selected in candidates,"unknown router candidate")
        _digest(router["receipt_sha256"])
        if status=="FALLBACK_RAW":
            _require(selected=="A" and p==raw,"fallback must preserve raw, including UNKNOWN")
        else:
            _require(candidates[selected]["status"]=="HISTORICAL" and p is not None and
                     p==candidates[selected]["probability"],"decision not bound to historical candidate")
    # Legacy donor arms measure Memory on fixed B only; not a router/decision donor claim.
    if b_status!="HISTORICAL":
        _require(all(x["status"]=="NOT_RUN" for x in case["memory"].values()),
                 "Memory may not apply on an unrun B")
        # Retain legacy A/B input/fallback provenance, but an unrun B is not
        # a measured zero-difference comparison in this V3 projection.
        case={**case,"brier_delta_B_minus_A":None,"adverse":None,
              "adverse_vi":"B chưa chạy; giá trị fallback không phải kết quả đo",
              "status":"UNKNOWN" if raw is None else "B_NOT_RUN_FALLBACK",
              "status_vi":"Không có xác suất" if raw is None else "B chưa chạy; dùng raw fallback"}
    deltas={name:None if case["y"] is None or raw is None or v["status"]!="HISTORICAL"
            else (v["probability"]-case["y"])**2-(raw-case["y"])**2
            for name,v in candidates.items() if name!="A"}
    return {**row,"case":case,"candidates":candidates,
            "historical_final_probability":p,"historical_decision_status":status,
            "candidate_brier_delta_vs_A":deltas,
            "memory_scope_vi":"Memory C/D là đối chứng trên B cố định; không phải donor của quyết định Router.",
            "source_availability_vi":"Không có mốc nguồn trước cutoff" if row["source_available_at"] is None
               else "Mốc nguồn khai báo; chưa xác thực độc lập"}


def _int31_scores(values, rows, display_scope):
    _require(type(values) is list and len(values)<=5,"invalid Intelligence 3.1 metrics")
    seen=set()
    for v in values:
        _fields(v,"comparison status requested_n paired_n delta_brier ci_lower ci_upper method receipt_sha256")
        comparison=v["comparison"]
        _require(comparison in ("B-A","E-A","F-A","C-B","D-B") and comparison not in seen,
                 "invalid or repeated paired comparison")
        seen.add(comparison)
        requested=v["requested_n"]
        _require(type(requested) is int and requested>=len(rows) and
                 (display_scope!="COMPLETE" or requested==len(rows)),"invalid score requested count")
        if comparison.endswith("-A"):
            deltas=[r["candidate_brier_delta_vs_A"][comparison[0]] for r in rows]
        else:
            arm=comparison[0]
            deltas=[r["case"]["memory"][arm]["brier_delta_vs_B"] for r in rows]
        known=[d for d in deltas if d is not None]
        status=v["status"]
        _require(status in ("NOT_RUN","MEASURED_EXPLORATORY"),"invalid metric status")
        if status=="NOT_RUN":
            _require(not known and all(v[k] is None for k in
                ("paired_n","delta_brier","ci_lower","ci_upper","method","receipt_sha256")),
                "NOT_RUN contradicts measured cases or contains metrics")
            continue
        _digest(v["receipt_sha256"])
        n=v["paired_n"];delta=v["delta_brier"]
        _require(type(n) is int and 0<n<=requested and n>=len(known),"invalid paired count")
        _require(type(delta) in (int,float) and -1<=delta<=1,"invalid Brier delta")
        if display_scope=="COMPLETE" or requested==len(rows):
            _require(n==len(known) and math.isclose(delta,fsum(known)/n,rel_tol=1e-12,abs_tol=1e-12),
                     "complete measured aggregate contradicts displayed paired cases")
        elif n==len(known):
            _require(math.isclose(delta,fsum(known)/n,rel_tol=1e-12,abs_tol=1e-12),
                     "covered paired delta contradicts displayed cases")
        lo,hi=v["ci_lower"],v["ci_upper"]
        if lo is None or hi is None:
            _require(lo is None and hi is None and v["method"] is None,"partial CI")
        else:
            _require(type(lo) in (int,float) and type(hi) in (int,float) and -1<=lo<=hi<=1,
                     "invalid Brier CI")
            _case_text(v["method"])
    return [{**v,"coverage":None if v["paired_n"] is None else v["paired_n"]/v["requested_n"]}
            for v in values]


def project_intelligence31_case_view(body):
    """Caller-pinned historical/synthetic view only; no job, source fetch or inference."""
    _fields(body,"schema scope as_of cohort_sha256 display_scope task rows scores")
    _require(body["schema"]==INTELLIGENCE31_SCHEMA and body["display_scope"] in ("EXCERPT","COMPLETE"),
             "invalid Intelligence 3.1 view or display scope")
    scopes={"SYNTHETIC_FIXTURE":"FIXTURE","PUBLIC_DEV_EXPLORATORY":"DEV"}
    _require(type(body["scope"]) is str and body["scope"] in scopes,"protected or unsupported scope")
    as_of=utc(body["as_of"])
    _require(as_of<=datetime.now(timezone.utc),"future intelligence snapshot")
    _digest(body["cohort_sha256"])
    task=body["task"]
    _fields(task,"task_id family event_definition source_version availability_basis")
    for value in task.values():_case_text(value)
    _require(type(body["rows"]) is list and 0<len(body["rows"])<=10000,"invalid historical cases")
    rows=[_int31_row(r,as_of,scopes[body["scope"]]) for r in body["rows"]]
    cases=[r["case"] for r in rows]
    _require(len({c["case_id"] for c in cases})==len(cases),"duplicate case")
    _require(len({(c["event_id"],utc(c["cutoff"])) for c in cases})==len(cases),"duplicate event/cutoff")
    _require(len({c["model_id"] for c in cases})==1,"mixed fixed model comparisons")
    scores=_int31_scores(body["scores"],rows,body["display_scope"])
    result={**body,"rows":rows,"scores":scores,"status":"PINNED_INTELLIGENCE31_READ_ONLY_NOT_AUTHENTICATED",
            "scope_vi":"DỮ LIỆU GIẢ LẬP — KHÔNG PHẢI KẾT QUẢ THỰC" if body["scope"]=="SYNTHETIC_FIXTURE"
                else "DEV HỒI CỨU KHAI BÁO — CHỈ KHÁM PHÁ",
            "note_vi":"UNKNOWN=null khác 0. Chưa chạy không có hiệu ứng; xác suất cuối chỉ là quyết định hồi cứu đã cung cấp. CI Brier không phải khoảng xác suất điểm.",
            "display_scope_vi":"Trích đoạn; điểm có thể bao phủ nhiều ca hơn" if body["display_scope"]=="EXCERPT"
                else "Bảng ca đầy đủ theo khai báo",
            "probability_issued":False,"job_created":False,"default_changed":False,"formal_gate_advanced":False}
    return {**result,"projection_sha256":fingerprint(result)}


def read_intelligence31_case_view(manifest_path, expected_manifest_sha256, table_path):
    """Internal read-only API; same input checks/projection as CLI and Tk."""
    return _read_pinned_evidence(manifest_path,expected_manifest_sha256,table_path,
                                 INTELLIGENCE31_MANIFEST,project_intelligence31_case_view)

# Intelligence 3.2 is the three explicitly published aggregate receipts, not
# a forecast/label-row reader. The source row pins below are frozen at import
# from the owner-designated #13 summaries, not generated by a new score run.
INTELLIGENCE32_SCHEMA = "APE.Intelligence32ReceiptSummary.v1"
INTELLIGENCE32_MANIFEST = "APE.Intelligence32ReceiptSummaryManifest.v1"

_INT32_PUBLISHED_ROW_PINS = {
    "TMIN_W04_OCT_NOV": "7f68e002998ee1d5ea423f055d4de43d6144a8ed01d586608cef90ae9be73a32",
    "TMIN_W09_JUNE": "ebe3ffb4f295dd21431b2b5badd2fa658bd8b94987f0094683aa8136367df574",
    "ROUTER_V22_METADATA": "a111596ac9d15ef18bd4683a2cc0a1e74caaa81b92fe5ace93f7b0f96e8674d7",
}


def _int32_count(v):
    _require(type(v) is int and 0 <= v, "invalid aggregate count")
    return v


def _int32_ci(v):
    if v is not None:
        _require(type(v) is list and len(v) == 2 and
                 all(type(x) in (int, float) and -1 <= x <= 1 for x in v) and v[0] <= v[1],
                 "invalid aggregate Brier interval")
    return v


def _int32_score_metrics(m):
    _fields(m, "requested_n paired_n event_n non_event_n unknown_n a_brier b_brier "
               "relative_gain_pct b_minus_a_ci7 b_minus_a_ci14 event_ci")
    for k in ("requested_n", "paired_n", "event_n", "non_event_n", "unknown_n"):
        _int32_count(m[k])
    _require(0 < m["paired_n"] <= m["requested_n"] and
             m["event_n"] + m["non_event_n"] == m["paired_n"] and
             m["unknown_n"] + m["paired_n"] == m["requested_n"],
             "inconsistent published count classes")
    a, b = m["a_brier"], m["b_brier"]
    _require(a is not None and b is not None, "missing published Brier")
    _case_probability(a); _case_probability(b)
    relative = m["relative_gain_pct"]
    if a == 0:
        _require(relative is None, "relative gain undefined for zero baseline")
    else:
        _require(type(relative) in (int, float) and
                 math.isclose(relative, 100 * (1 - b / a), rel_tol=1e-6, abs_tol=0.0001),
                 "relative gain inconsistent with reported Brier")
    for k in ("b_minus_a_ci7", "b_minus_a_ci14", "event_ci"):
        _int32_ci(m[k])
    _require(m["event_n"] > 0 or m["event_ci"] is None,
             "empty event class cannot have an interval")
    return {**m, "coverage": m["paired_n"] / m["requested_n"],
            "b_minus_a_from_reported_brier": float(Decimal(str(b)) - Decimal(str(a)))}


def _int32_router_metrics(m):
    _fields(m, "directional_pairs prior_ab_receipt_pairs compatible_target_horizon_pairs "
               "verified_common_pair_ids prior_full_abef considered_decisions learned_decisions "
               "switches fallbacks scored_comparisons regret")
    for k, v in m.items():
        if k != "regret":
            _int32_count(v)
    _require(m["prior_ab_receipt_pairs"] <= m["directional_pairs"] and
             m["compatible_target_horizon_pairs"] <= m["directional_pairs"] and
             m["verified_common_pair_ids"] <= m["compatible_target_horizon_pairs"] and
             m["prior_full_abef"] <= m["prior_ab_receipt_pairs"] and
             m["learned_decisions"] == m["switches"] == m["scored_comparisons"] == 0 and
             m["fallbacks"] == m["considered_decisions"] and m["regret"] is None,
             "metadata-only NOT_RUN cannot contain measured decision effect")
    return m


def project_intelligence32_receipt_summary(body):
    """Show pinned published summaries or an explicitly synthetic control.

    This is not a generic evaluator: no p/y rows, no score recomputation,
    no live model, and no inferred eligibility from fallback.
    """
    _fields(body, "schema scope as_of rows")
    _require(body["schema"] == INTELLIGENCE32_SCHEMA and
             body["scope"] in ("PUBLISHED_AGGREGATES", "SYNTHETIC_FIXTURE"),
             "unsupported Intelligence 3.2 receipt scope")
    published = body["scope"] == "PUBLISHED_AGGREGATES"
    as_of = utc(body["as_of"])
    _require(as_of <= datetime.now(timezone.utc), "future receipt summary")
    _require(type(body["rows"]) is list and len(body["rows"]) == 3,
             "three designated aggregate receipts required")
    rows = []
    seen = set()
    for row in body["rows"]:
        _fields(row, "case_id source metrics row_sha256")
        case_id = row["case_id"]
        _require(type(case_id) is str and case_id in _INT32_PUBLISHED_ROW_PINS and case_id not in seen,
                 "unexpected or duplicate aggregate case")
        seen.add(case_id)
        pin = _digest(row["row_sha256"])
        _require(fingerprint({k: v for k, v in row.items() if k != "row_sha256"}) == pin,
                 "aggregate row pin mismatch")
        if published:
            _require(pin == _INT32_PUBLISHED_ROW_PINS[case_id],
                     "published receipt differs from frozen aggregate/provenance")
            _fields(row["source"], "url receipt_at body_sha256 artifact_sha256")
            _digest(row["source"]["body_sha256"]); _digest(row["source"]["artifact_sha256"])
            _past(row["source"]["receipt_at"], as_of)
        else:
            _require(row["source"] is None, "synthetic fixture cannot carry published receipt provenance")
        router = case_id == "ROUTER_V22_METADATA"
        metrics = _int32_router_metrics(row["metrics"]) if router else _int32_score_metrics(row["metrics"])
        if router:
            summary = (f"Router: {metrics['learned_decisions']}/{metrics['considered_decisions']} quyết định học được; "
                       f"{metrics['compatible_target_horizon_pairs']}/{metrics['directional_pairs']} cặp tương thích; "
                       f"{metrics['fallbacks']} fallback raw không phải quyết định học.")
            missing = "Thiếu cặp cùng mục tiêu/horizon, ID chung đã xác minh và arm A/B/E/F trước cutoff; regret=null (chưa đo)."
            next_evidence = "Tác vụ DEV mới độc lập, cùng hợp đồng, OOF và known_at trước cutoff; tách mô phỏng lịch sử khỏi card thực."
            evidence_kind = "METADATA_ONLY_NOT_RUN"
        elif case_id == "TMIN_W04_OCT_NOV":
            summary = (f"Tmin tháng 10–11: A={metrics['a_brier']!r}, B={metrics['b_brier']!r}; "
                       f"giảm Brier {metrics['relative_gain_pct']}% (hồi cứu), n={metrics['paired_n']}/{metrics['requested_n']}.")
            missing = "CI của B−A không được công bố ở biên nhận này; CI C−A không được gán cho B. Chưa có bằng chứng dự báo tương lai."
            next_evidence = "Model B đúng fit 01/11 với hash độc lập, dữ liệu lạnh mới và đánh giá đóng băng; nghiệm thu khoa học riêng."
            evidence_kind = "RETROSPECTIVE_AGGREGATE"
        else:
            summary = (f"Tmin W09 tháng 6: {metrics['event_n']} sự kiện / {metrics['paired_n']} ca biết nhãn; "
                       f"A={metrics['a_brier']!r}, B={metrics['b_brier']!r}.")
            missing = "Lớp có sự kiện trống ở biên nhận thật W09; CI lớp đó là null, không phải 0. Mẫu số A rất nhỏ."
            next_evidence = "Đánh giá lạnh độc lập có đủ cả hai lớp, cùng cặp và điểm thời gian, không chỉnh theo W09."
            evidence_kind = "RETROSPECTIVE_AGGREGATE"
        # No synthetic sample may be described as a newly observed result.
        if not published:
            summary = "GIẢ LẬP — " + summary
            missing = "Mô phỏng kiểm thử giao diện; không suy luận hiệu quả trên dữ liệu thật."
            next_evidence = "Không sử dụng fixture như bằng chứng dự báo."
            evidence_kind = "SYNTHETIC_FIXTURE"
        rows.append({**row, "metrics": metrics, "evidence_kind": evidence_kind,
                     "summary_vi": summary, "missing_vi": missing, "next_evidence_vi": next_evidence,
                     "probability": None})
    result = {**body, "rows": rows,
              "status": "PINNED_INTELLIGENCE32_AGGREGATES_READ_ONLY_NOT_AUTHENTICATED",
              "scope_vi": ("BIÊN NHẬN ĐÃ CÔNG BỐ — CHỈ HỒI CỨU/TỔNG HỢP; KHÔNG DỰ BÁO MỚI"
                           if published else "DỮ LIỆU GIẢ LẬP — KHÔNG PHẢI KẾT QUẢ THỰC"),
              "provenance_vi": ("Pin nội dung tổng hợp và hash thân bình luận #13 đã đối chiếu lúc chuẩn bị; "
                                "không đọc lại nguồn trong Console, receipt_at không phải thời điểm khả dụng trước dự báo."
                                if published else "Fixture không có biên nhận thật."),
              "default_reason_vi": ("Giữ mặc định A: W04 chỉ có kết quả hồi cứu; W09 B bất lợi và thiếu lớp sự kiện; "
                                    "Router không có cặp hợp lệ. Chưa nghiệm thu dự báo tương lai."
                                    if published else "Không thay mặc định từ fixture."),
              "note_vi": "0 là số đếm thật; null là chưa có phép đo. Không chấm lại p/y, không tạo job.",
              "probability": None, "probability_issued": False, "job_created": False,
              "default_changed": False, "formal_gate_advanced": False}
    return {**result, "projection_sha256": fingerprint(result)}


def read_intelligence32_receipt_summary(manifest_path, expected_manifest_sha256, table_path):
    """Internal read-only API; CLI and Tk use the same projection."""
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 INTELLIGENCE32_MANIFEST, project_intelligence32_receipt_summary)

# A compact historical aggregate view of three published calibration decisions.
# Fixed public receipt row pins, not a new evaluator, model registry, or p/y store.
CALIBRATION_ABSTENTION_SCHEMA = "APE.CalibrationAbstentionSummary.v1"
CALIBRATION_ABSTENTION_SCHEMA_V2 = "APE.CalibrationAbstentionSummary.v2"
_INT39_CALIBRATION_CASE = "INT39_NAHA_EXTERNAL_WITH_NAGO_TRANSPORT"
_INT39_CALIBRATION_PIN = "8d2e3d4a99bfa9d7aea901d4508c20d70cde1b9d40991d3a1b47103c6de93f21"
CALIBRATION_ABSTENTION_MANIFEST = "APE.CalibrationAbstentionSummaryManifest.v1"
_CALIBRATION_ABSTENTION_PINS = {
    "INT37_TOKYO_EXTERNAL": "522b785b46b8f33aa4850e1f99bba53101518327353ff7e6ad758d053c5fced3",
    "INT38_DONOR_OOF": "3e2bb22ddf80d8d5f5ce1f82577624a516ec190a93dd98001aeea2c159cc46c0",
    "INT38_EXTERNAL": "4b8ee4ab7243e3c97ae83d94f703e2e4888c80d72e96cfa1f16f7999dcbe886e",
}


def _abstention_num(v, lower=None, upper=None):
    if v is not None:
        _require(type(v) in (int, float) and math.isfinite(v) and
                 (lower is None or v >= lower) and (upper is None or v <= upper),
                 "invalid published aggregate number")
    return v


def _abstention_delta(candidate, raw, reported):
    if candidate is None or raw is None:
        return None
    derived = float(Decimal(str(candidate)) - Decimal(str(raw)))
    if reported is not None:
        _require(math.isclose(derived, reported, rel_tol=1e-7, abs_tol=1e-8),
                 "signed candidate-minus-raw delta disagrees with reported scores")
    return derived


def _abstention_candidate(c, metrics):
    _fields(c, "candidate brier nll delta_brier delta_nll ci_brier ci_nll "
               "event_delta_brier nonevent_delta_brier better worse ties station_adverse "
               "threshold_minus_delta_brier threshold_plus_delta_brier")
    _case_text(c["candidate"])
    for k in ("brier",):
        _abstention_num(c[k], 0, 1)
    _abstention_num(c["nll"], 0)
    for k in ("delta_brier", "event_delta_brier", "nonevent_delta_brier",
              "threshold_minus_delta_brier", "threshold_plus_delta_brier"):
        _abstention_num(c[k], -1, 1)
    _abstention_num(c["delta_nll"])
    _int32_ci(c["ci_brier"])
    if c["ci_nll"] is not None:
        _require(type(c["ci_nll"]) is list and len(c["ci_nll"]) == 2 and
                 all(_abstention_num(x) is not None for x in c["ci_nll"]) and
                 c["ci_nll"][0] <= c["ci_nll"][1], "invalid NLL interval")
    signs = (c["better"], c["worse"], c["ties"])
    if any(x is not None for x in signs):
        _require(all(type(x) is int and x >= 0 for x in signs) and
                 sum(signs) == metrics["paired_n"], "inconsistent paired direction counts")
    for n, k in ((metrics["event_n"], "event_delta_brier"),
                 (metrics["non_event_n"], "nonevent_delta_brier")):
        _require(n > 0 or c[k] is None, "empty class cannot have measured delta")
    if c["station_adverse"] is not None:
        _require(type(c["station_adverse"]) is list and
                 c["station_adverse"] == [47412, 47772],
                 "invalid published adverse station list")
    db = _abstention_delta(c["brier"], metrics["raw_brier"], c["delta_brier"])
    dn = _abstention_delta(c["nll"], metrics["raw_nll"], c["delta_nll"])
    return {**c, "delta_brier_from_reported_scores": db,
            "delta_nll_from_reported_scores": dn}


def _int39_transport_view(transport, as_of):
    """Validate published forecast-feature coverage, not outcome performance."""
    _fields(transport, "source metrics")
    source = transport["source"]
    _fields(source, "url receipt_at body_sha256 artifact_sha256")
    _digest(source["body_sha256"]); _digest(source["artifact_sha256"])
    stamp = _past(source["receipt_at"], as_of)
    m = transport["metrics"]
    _fields(m, "decision state forecast_n support_n threshold_iqr_c cool_n warm_n cool_active "
               "warm_active cool_median_iqr_c warm_median_iqr_c active_delta_pp active_ci_pp "
               "median_iqr_delta_c median_iqr_ci_c zero_labels zero_score memory_outcome")
    for k in ("forecast_n", "support_n", "cool_n", "warm_n", "cool_active", "warm_active"):
        _int32_count(m[k])
    _require(m["decision"] == "DIRECTIONAL_SUPPORT_ONLY" and m["state"] == "FORECAST_ONLY_DIAGNOSTIC"
             and m["zero_labels"] is True and m["zero_score"] is True and m["memory_outcome"] is None,
             "Nago is feature coverage only, never outcome or Memory evidence")
    _require(m["support_n"] + m["cool_n"] + m["warm_n"] == m["forecast_n"] and
             0 < m["cool_n"] and 0 < m["warm_n"] and m["cool_active"] <= m["cool_n"] and
             m["warm_active"] <= m["warm_n"], "invalid Nago coverage counts")
    for k in ("threshold_iqr_c", "cool_median_iqr_c", "warm_median_iqr_c"):
        _require(_abstention_num(m[k], 0) is not None, "missing published IQR")
    for k, bound in (("active_ci_pp", 100), ("median_iqr_ci_c", None)):
        ci = m[k]
        _require(type(ci) is list and len(ci) == 2 and
                 all(_abstention_num(v, -bound if bound else None, bound) is not None for v in ci)
                 and ci[0] <= ci[1], "invalid Nago diagnostic interval")
    _require(_abstention_num(m["active_delta_pp"], -100, 100) is not None and
             _abstention_num(m["median_iqr_delta_c"]) is not None, "missing diagnostic delta")
    warm = m["warm_active"] / m["warm_n"]; cool = m["cool_active"] / m["cool_n"]
    _require(math.isclose((warm-cool)*100, m["active_delta_pp"], abs_tol=.0051) and
             math.isclose(m["warm_median_iqr_c"]-m["cool_median_iqr_c"], m["median_iqr_delta_c"], abs_tol=1e-9),
             "published Nago arithmetic mismatch")
    return {**transport, "metrics": {**m, "cool_activation_fraction": cool, "warm_activation_fraction": warm},
            "limitation_vi": ("Nago chỉ đo phân bố đặc trưng dự báo; không có nhãn, không chấm Brier/NLL, "
                              "không phải độ chính xác, Memory hoặc bằng chứng cải thiện xác suất. "
                              "Vintage hồi cứu chưa nghiêm ngặt; Naha/Nago kề nhau và khác mùa/năm.")}, stamp


def project_calibration_abstention_summary(body):
    """Read the exact published aggregate receipts only; never calculate a new score."""
    _fields(body, "schema scope as_of rows")
    v2 = body["schema"] == CALIBRATION_ABSTENTION_SCHEMA_V2
    _require(body["schema"] in (CALIBRATION_ABSTENTION_SCHEMA, CALIBRATION_ABSTENTION_SCHEMA_V2) and
             body["scope"] == "PUBLISHED_AGGREGATES", "unsupported calibration receipt scope")
    as_of = utc(body["as_of"])
    _require(as_of <= datetime.now(timezone.utc), "future calibration evidence")
    pins = dict(_CALIBRATION_ABSTENTION_PINS)
    if v2:
        pins[_INT39_CALIBRATION_CASE] = _INT39_CALIBRATION_PIN
    _require(type(body["rows"]) is list and len(body["rows"]) == len(pins),
             "exact designated calibration receipts required for version")
    rows = []
    expected = tuple(pins)
    stamps = []
    for row, case in zip(body["rows"], expected):
        int39 = case == _INT39_CALIBRATION_CASE
        _fields(row, "case_id source metrics row_sha256 transport" if int39 else "case_id source metrics row_sha256")
        _require(row["case_id"] == case, "unexpected calibration case/order")
        pin = _digest(row["row_sha256"])
        _require(pin == fingerprint({k: v for k, v in row.items() if k != "row_sha256"})
                 == pins[case], "published calibration receipt pin mismatch")
        source = row["source"]
        _fields(source, "url receipt_at body_sha256 artifact_sha256")
        _digest(source["body_sha256"]); _digest(source["artifact_sha256"])
        stamps.append(_past(source["receipt_at"], as_of))
        m = row["metrics"]
        _fields(m, "requested_n paired_n event_n non_event_n unknown_n date_clusters "
                   "raw_brier raw_nll selected decision threshold_sensitivity candidates")
        for k in ("requested_n", "paired_n", "event_n", "non_event_n", "unknown_n", "date_clusters"):
            _int32_count(m[k])
        _require(0 < m["paired_n"] <= m["requested_n"] and
                 m["event_n"] + m["non_event_n"] == m["paired_n"] and
                 m["unknown_n"] + m["paired_n"] == m["requested_n"] and
                 0 < m["date_clusters"] <= m["requested_n"], "inconsistent aggregate counts")
        _abstention_num(m["raw_brier"], 0, 1); _abstention_num(m["raw_nll"], 0)
        _require(m["selected"] == "A", "published decision must retain raw A")
        names = {"INT37_TOKYO_EXTERNAL": ("B", "C"),
                 "INT38_DONOR_OOF": ("I", "S"),
                 "INT38_EXTERNAL": ("E", "I", "S", "selected"),
                 _INT39_CALIBRATION_CASE: ("C", "selected")}[case]
        _require(type(m["candidates"]) is list and
                 tuple(c["candidate"] for c in m["candidates"]) == names,
                 "unexpected published candidate sequence")
        cs = [_abstention_candidate(c, m) for c in m["candidates"]]
        if case == "INT37_TOKYO_EXTERNAL":
            _require(m["decision"] == "RETAIN_A_AFTER_EXTERNAL" and
                     m["threshold_sensitivity"] == "REVERSAL" and
                     cs[0]["threshold_minus_delta_brier"] < 0 < cs[0]["threshold_plus_delta_brier"],
                     "Tokyo sensitivity/decision mismatch")
            question = "Vì sao không dùng hiệu chỉnh Tokyo?"
            answer = (f"Brier A={m['raw_brier']}, B={cs[0]['brier']} (45/46 ca biết nhãn). "
                      f"CI Δ B−A {cs[0]['ci_brier']} chứa 0; cả 17 ca không xảy ra bị hại. "
                      f"Ngưỡng +0.1°C đảo chiều Δ={cs[0]['threshold_plus_delta_brier']}. Giữ A.")
            limitation = "Đánh giá hồi cứu; đây không phải quyết định router đã đóng băng trước held."
        elif case == "INT38_DONOR_OOF":
            _require(m["decision"] == "SELECT_A_DONOR_OOF" and
                     m["raw_brier"] is None and m["raw_nll"] is None and
                     m["threshold_sensitivity"] is None and
                     all(c["delta_brier"] > 0 and c["delta_nll"] > 0 for c in cs),
                     "donor abstention does not match published deterioration")
            question = "Router chọn A dựa vào gì trước khi xem held?"
            answer = (f"OOF donor {m['paired_n']} ca ({m['event_n']} xảy ra, {m['non_event_n']} không). "
                      f"I: Δ Brier {cs[0]['delta_brier']:+}, Δ NLL {cs[0]['delta_nll']:+}; "
                      f"S: Δ Brier {cs[1]['delta_brier']:+}, Δ NLL {cs[1]['delta_nll']:+}. "
                      "Không ứng viên nào đạt; chọn A trước khi nhận nhãn held.")
            limitation = ("Cả hai làm hại lớp không xảy ra; mức hại theo lớp không công bố bằng số ở biên nhận này. "
                          "Đây là quyết định nghiên cứu donor, không phải Memory hoặc router sản xuất.")
        elif int39:
            c, selected = cs
            _require(m["decision"] == "SELECT_A_EXTERNAL_EQUALITY" and
                     m["threshold_sensitivity"] == "ADVERSE_BOTH" and
                     selected["brier"] == m["raw_brier"] and selected["nll"] == m["raw_nll"] and
                     selected["delta_brier"] == selected["delta_nll"] == 0 and
                     selected["ci_brier"] == [0, 0] and selected["better"] == selected["worse"] == 0 and
                     selected["ties"] == m["paired_n"], "INT39 fixed selected A equality mismatch")
            _require(c["delta_brier"] > 0 and c["ci_brier"][0] < 0 < c["ci_brier"][1] and
                     c["delta_nll"] < 0 and c["ci_nll"][0] < 0 < c["ci_nll"][1] and
                     c["event_delta_brier"] < 0 < c["nonevent_delta_brier"] and
                     c["threshold_minus_delta_brier"] > 0 and c["threshold_plus_delta_brier"] > 0,
                     "INT39 published class/sensitivity/interval mismatch")
            class_delta = (c["event_delta_brier"]*m["event_n"] +
                           c["nonevent_delta_brier"]*m["non_event_n"])/m["paired_n"]
            _require(math.isclose(class_delta,c["delta_brier"],abs_tol=1e-6),
                     "INT39 published rounded class delta mismatch")
            transport, stamp = _int39_transport_view(row["transport"],as_of)
            stamps.append(stamp)
            question = "Vì sao giữ A ở Naha và Nago nói lên điều gì?"
            relative_worse = (c["brier"]/m["raw_brier"]-1)*100
            answer = (f"A được cố định trước mở TEST; {m['paired_n']}/{m['requested_n']} ca, selected=A (41 hòa). "
                      f"C Brier kém {relative_worse:.2f}% (CI Δ C−A {c['ci_brier']} chứa 0); "
                      f"C giảm NLL nhưng CI {c['ci_nll']} chứa 0. "
                      f"Lớp không xảy ra Δ Brier {c['nonevent_delta_brier']:+}. "
                      f"Nago: kích hoạt mùa mát 4/24, mùa ấm 24/24 (+{transport['metrics']['active_delta_pp']} điểm phần trăm).")
            limitation = ("Naha hồi cứu một trạm/số ca nhỏ, C chỉ là đối chứng, không chọn lại. "
                          + transport["limitation_vi"])
            row = {**row, "transport": transport}
        else:
            selected = cs[-1]
            _require(m["decision"] == "SELECT_A_EXTERNAL_EQUALITY" and
                     m["threshold_sensitivity"] == "UNCHANGED" and
                     selected["brier"] == m["raw_brier"] == cs[0]["brier"] and
                     selected["nll"] == m["raw_nll"] == cs[0]["nll"] and
                     selected["delta_brier"] == selected["delta_nll"] == 0 and
                     selected["ci_brier"] == [0, 0] and selected["better"] == selected["worse"] == 0 and
                     selected["ties"] == m["paired_n"], "locked selected A equality mismatch")
            question = "Nếu dùng I hoặc S thay cho A thì sao?"
            answer = (f"Held {m['paired_n']}/{m['requested_n']} ca, {m['date_clusters']} cụm ngày; "
                      f"A=selected {m['raw_brier']} Brier, Δ=0 (mọi ca hòa). "
                      f"I={cs[1]['brier']}, CI Δ {cs[1]['ci_brier']}; "
                      f"S={cs[2]['brier']}, CI Δ {cs[2]['ci_brier']}. "
                      "Abstention tránh suy giảm điểm quan sát, nhưng cả hai CI đều chứa 0.")
            limitation = ("15 cụm ngày, hai trạm phụ thuộc theo ngày; ±0.1°C không đổi kết quả. "
                          "Đối chứng I/S mô tả, không tuyển chọn lại hoặc chứng minh hiệu quả tương lai.")
        rows.append({**row, "metrics": {**m, "candidates": cs,
                                       "coverage": m["paired_n"]/m["requested_n"]},
                     "question_vi": question, "answer_vi": answer, "limitation_vi": limitation})
    _require(stamps == sorted(set(stamps)), "published receipt chronology not strictly increasing")
    if v2:
        _require(stamps[-1] == as_of, "v2 latest receipt must match as_of")
    result = {**body, "rows": rows,
              "status": "PINNED_CALIBRATION_ABSTENTION_READ_ONLY_NOT_AUTHENTICATED",
              "scope_vi": "HỒI CỨU KHÁM PHÁ — KHÔNG PHẢI DỰ BÁO HÔM NAY",
              "note_vi": ("Δ = ứng viên trừ A; dương là xấu hơn. CI là bất định điểm tổng hợp, không phải xác suất sự kiện. "
                          "null là chưa công bố/chưa đo, không phải 0. Không chấm lại p/y."),
              "probability": None, "probability_issued": False, "job_created": False,
              "default_changed": False, "formal_gate_advanced": False}
    if v2:
        result.update(p_baseline=None, p_candidate=None)
    return {**result, "projection_sha256": fingerprint(result)}


def read_calibration_abstention_summary(manifest_path, expected_manifest_sha256, table_path):
    """Same exact local pinned reader as existing historical aggregate views."""
    return _read_pinned_evidence(manifest_path, expected_manifest_sha256, table_path,
                                 CALIBRATION_ABSTENTION_MANIFEST, project_calibration_abstention_summary)
