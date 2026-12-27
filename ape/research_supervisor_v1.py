"""Bounded local research supervisor on the PR72 one-batch ledger format.

No scheduler, external handler or production authority. Reservations are
charged before execution, time is a cooperative cap (not an OS resource limit).
"""
import hashlib
import os
import sqlite3
import time
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from .core import canonical_json, fingerprint, parse_json, code_fingerprint
from .research_loop_v3 import (_fields, _int, _text, _digest, _connect_existing,
                               _schema_check, _append, _regular_db, MAX_DB_BYTES, MAX_PLAN_BYTES)
from .algorithm_walk_v3 import run as run_v3, configuration, VERSION as V3_VERSION
from .algorithm_candidates_v3 import options
from .validation import _utc
from .walk_forward import (dataset, walk_forward_folds, _key, _admit, _visible,
                           _verify_source, _verify_model, _loss, summarize_pairs)
from .forecast_contract import verify_prediction
from .model_registry import BASELINE, primary_metric
from .research_memory import (verify_research_memory, rank_research_proposals,
                              seal_exploratory_receipt)

VERSION = "APE.ResearchSupervisor.v1"
MAX_JOBS = 5
MAX_TARGETS = 180
MAX_RECEIPT = 12 * 1024 * 1024
MAX_RAW = 32 * 1024 * 1024
MAX_FITS = 4000
MAX_SECONDS = 3600
HANDLERS = ("VERIFY_DATA", "PROFILE", "BENCHMARK_V3", "DIAGNOSE_POSTHOC", "MEMORY")
TIME_GRACE = 5  # lease grace after cooperative job cap, not extra budget


def _hash_bytes(path):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_RAW+1)
    if not 0<len(raw)<=MAX_RAW:
        raise ValueError("bounded source bytes required")
    return hashlib.sha256(raw).hexdigest(),len(raw)


def source_binding(payload, *, source_url, license, raw_path=None,
                   raw_sha256=None, raw_size=None, reference=None, registry_record=None):
    """Local byte verification at creation, not remote authentication.

    Fixture binding does not authorize a real source. Real source must be
    caller-authorized public historical, exact raw bytes verified here.
    """
    if raw_path is None:
        if any(v is not None for v in (raw_sha256,raw_size,reference,registry_record)):
            raise ValueError("fixture cannot claim real source evidence")
        mode="SYNTHETIC_FIXTURE_ONLY"
    else:
        _digest(raw_sha256);_int(raw_size,1,MAX_RAW);_text(reference)
        if _hash_bytes(raw_path)!=(raw_sha256,raw_size):
            raise ValueError("local source bytes differ")
        mode="PUBLIC_HISTORICAL_LOCAL_BYTES_CHECKED_AT_INIT_NOT_REMOTE_AUTHENTICATED"
    binding={"mode":mode,"source_url":source_url,"license":license,
            "raw_sha256":raw_sha256,"raw_size":raw_size,"reference":reference,
            "payload_sha256":fingerprint(payload),"registry_record":registry_record}
    return _verify_binding(payload,binding)


def _verify_binding(payload,b):
    _fields(b,"mode source_url license raw_sha256 raw_size reference payload_sha256 registry_record")
    _text(b["source_url"]);_text(b["license"]);_text(payload["provenance"]["availability_basis"])
    if b["payload_sha256"]!=fingerprint(payload) or any(
            b[k]!=payload["provenance"][k] for k in ("source_url","license")):
        raise ValueError("source/payload provenance mismatch")
    if b["mode"]=="SYNTHETIC_FIXTURE_ONLY":
        if not b["source_url"].startswith("synthetic:") or any(b[k] is not None for k in ("raw_sha256","raw_size","reference","registry_record")):
            raise ValueError("fixture source claims")
    elif b["mode"]=="PUBLIC_HISTORICAL_LOCAL_BYTES_CHECKED_AT_INIT_NOT_REMOTE_AUTHENTICATED":
        _digest(b["raw_sha256"]);_int(b["raw_size"],1,MAX_RAW);_text(b["reference"])
        unknown={"","UNKNOWN","UNVERIFIED","NOT_VERIFIED","NONE","N/A"}
        if (not b["source_url"].startswith("https://") or b["license"].strip().upper() in unknown
                or payload["provenance"]["availability_basis"].strip().upper() in unknown
                or b["registry_record"] is None):
            raise ValueError("public source requires explicit licensed/availability registry evidence")
        from .source_registry_v1 import verify_source
        r=verify_source(b["registry_record"])
        if (r["snapshot_sha256"]!=b["raw_sha256"] or r["snapshot_bytes"]!=b["raw_size"]
                or r["source_url"]!=b["source_url"] or r["license"]!=b["license"]
                or r["retention"]!="ALLOWED" or r["availability_verification"] not in
                   ("RETROSPECTIVE_PROXY","DOCUMENTED_AS_PUBLISHED")
                or not r["availability_evidence_ref"]
                or r["semantics"]["target_definition"]!=payload["targets"][0]["target_definition"]
                or r["semantics"]["timezone"]!=payload["provenance"]["timezone"]
                or r["semantics"]["availability_basis"]!=payload["provenance"]["availability_basis"]):
            raise ValueError("source registry binding differs from verified raw/protocol")
    else:
        raise ValueError("unknown source effect authority")
    return b


def _payload(payload):
    _fields(payload,"config provenance targets observations reconciled_at algorithm_options")
    c=configuration(payload["config"]); opt=options(payload["algorithm_options"])
    _fields(payload["provenance"],"source_url license timezone availability_basis")
    for v in payload["provenance"].values():_text(v)
    ts, rev=dataset(payload["targets"],payload["observations"])
    if len(ts)>MAX_TARGETS or len(c["candidates"])!=1 or len({_key(t) for t in ts})!=1 or ts[0]["spec"]["kind"]!="binary":
        raise ValueError("one bounded series/shape and one model per research batch")
    if len(payload["observations"])>MAX_TARGETS*4:
        raise ValueError("bounded revision count")
    cut=_utc(payload["reconciled_at"])
    folds=list(walk_forward_folds(ts,c))
    fitcap=sum(len(f["test"]) for f in folds)*2*c["max_fit_attempts"]
    if not 0<fitcap<=MAX_FITS:raise ValueError("fit reservation cap")
    return c,opt,ts,rev,cut,folds,fitcap


def _job(plan,kind,parents,mode):
    if kind not in HANDLERS:raise ValueError("unknown handler")
    body={"handler":kind,"parent_receipt_ids":parents,"mode":mode,
          "dataset_sha256":plan["source"]["payload_sha256"],
          "protocol_sha256":plan["protocol_sha256"],
          "seconds":plan["job_seconds"][kind],
          "fit_units":plan["fit_reservation"] if kind=="BENCHMARK_V3" else 0}
    return {**body,"job_id":fingerprint(body)}


def prepare_batch(payload,source,memory,budget,job_seconds,proposal,*,scope="LOCAL_OFFLINE_RESEARCH"):
    if scope!="LOCAL_OFFLINE_RESEARCH":raise ValueError("external scope refused")
    c,opt,ts,rev,cut,folds,fitcap=_payload(payload);_verify_binding(payload,source)
    memory=verify_research_memory(memory)
    ranking=rank_research_proposals(memory,[proposal])
    _fields(budget,"jobs fits seconds")
    _int(budget["jobs"],1,MAX_JOBS);_int(budget["fits"],0,MAX_FITS);_int(budget["seconds"],1,MAX_SECONDS)
    _fields(job_seconds," ".join(HANDLERS))
    for v in job_seconds.values():_int(v,1,MAX_SECONDS)
    protocol={"version":"APE.ResearchSupervisorProtocol.v1","snapshot_sha256":source["payload_sha256"],
              "v3_config":c,"algorithm_options":opt,"provenance":payload["provenance"],
              "reconciled_at":cut,"baseline":BASELINE,"metric":primary_metric(ts[0]["spec"]),
              "target_definition":ts[0]["target_definition"],"shape":ts[0]["spec"],
              "first_held_origin":folds[0]["origin"],"initial_development_start":folds[0]["development_start"],
              "falsification":"candidate paired loss not below baseline; no superiority or promotion claimed","secondary_logloss_epsilon":1e-12,
              "child_scope":"POSTHOC_SAME_COHORT_DIAGNOSTIC_NOT_CONFIRMATION"}
    body={"version":VERSION,"payload":payload,"source":source,"memory":memory,
          "proposal":proposal,"ranking":ranking,"budget":budget,"job_seconds":job_seconds,
          "fit_reservation":fitcap,"protocol":protocol,"protocol_sha256":fingerprint(protocol),
          "code_sha256":code_fingerprint(),"execution_scope":scope,
          "formal_gate_advanced":False,"external_effects_authorized":False}
    if len(canonical_json(body).encode())>MAX_PLAN_BYTES:raise ValueError("plan size cap")
    return {**parse_json(canonical_json(body)),"batch_sha256":fingerprint(body)}


def _verify_plan(plan,*,historical_code_sha256=None):
    # Code fingerprint is intentionally frozen for continuation. A newer
    # package may inspect via a retained exact checkout; it may not resume.
    p=prepare_batch(plan["payload"],plan["source"],plan["memory"],plan["budget"],
                    plan["job_seconds"],plan["proposal"],scope=plan["execution_scope"])
    if historical_code_sha256 is not None:
        if _digest(historical_code_sha256)!=plan["code_sha256"]:raise ValueError("historical code pin mismatch")
        p["code_sha256"]=historical_code_sha256
        p["batch_sha256"]=fingerprint({k:v for k,v in p.items() if k!="batch_sha256"})
    if canonical_json(p)!=canonical_json(plan):raise ValueError("batch plan or runtime changed")
    return p


def initialize_batch(path,payload,source,memory,budget,job_seconds,proposal,*,raw_path=None,scope="LOCAL_OFFLINE_RESEARCH",require_new=False):
    if type(require_new) is not bool:raise ValueError("invalid fresh-only flag")
    if source["mode"]!="SYNTHETIC_FIXTURE_ONLY":
        if raw_path is None or _hash_bytes(raw_path)!=(source["raw_sha256"],source["raw_size"]):
            raise ValueError("actual raw bytes required at initialization")
    plan=prepare_batch(payload,source,memory,budget,job_seconds,proposal,scope=scope)
    path=Path(path).absolute()
    try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        if require_new:raise ValueError("fresh-only queue already exists")
        with closing(_connect_existing(path)) as conn,conn:
            conn.execute("BEGIN")
            old,_=_state(conn)
            if old!=plan:raise ValueError("different existing batch")
        return read_checkpoint(path)
    os.close(fd)
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE loop_manifest (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("CREATE TABLE loop_events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("INSERT INTO loop_manifest VALUES (1,?,?)",(canonical_json(plan),plan["batch_sha256"]))
    return read_checkpoint(path)

def _profile(plan):
    c,opt,ts,rev,cut,folds,_=_payload(plan["payload"])
    first=folds[0]
    train=[r for t in first["train"] for r,e in [_admit(t,rev,first["development_start"])] if r is not None]
    result={"boundary":first["development_start"],"first_test_origin":first["origin"],
            "train_rows":len(train),"train_sha256":fingerprint(train),
            "train_rate":sum(r["label"] for r in train)/len(train) if train else None,
            "raw_train_targets":len(first["train"]),"future_label_values_used":False,
            "routing":None,"routing_status":"CORE_TRAIN_ONLY_NO_BF_RECORD"}
    if plan["source"]["registry_record"] is not None:
        from .routing_profile_v1 import route
        result["routing"]=route(plan["payload"],first["test"][0]["target_id"],plan["source"]["registry_record"])
        decision=result["routing"]
        if (decision["admitted_train_sha256"]!=result["train_sha256"]
                or decision["target"]!=first["test"][0] or decision["train_cutoff"]!=result["boundary"]
                or decision["formal_gate_advanced"] is not False
                or decision["decision_sha256"]!=fingerprint({k:v for k,v in decision.items() if k!="decision_sha256"})):
            raise ValueError("B/F routing disagrees with frozen train boundary")
        result["routing_status"]="DECLARED_BF_ROUTE_RECEIPT"
    return result


def _source_report(plan):
    c,opt,ts,rev,cut,folds,_=_payload(plan["payload"])
    return {"snapshot_sha256":plan["source"]["payload_sha256"],
            "raw_sha256":plan["source"]["raw_sha256"],
            "raw_size":plan["source"]["raw_size"],"source_mode":plan["source"]["mode"],
            "target_count":len(ts),"revision_count":len(plan["payload"]["observations"]),
            "planned_issued_count":sum(len(f["test"]) for f in folds),
            "chronology_basis":plan["payload"]["provenance"]["availability_basis"],
            "local_byte_verification":"NO_RAW_BYTES_SYNTHETIC_FIXTURE" if plan["source"]["mode"]=="SYNTHETIC_FIXTURE_ONLY" else "AT_INITIALIZATION_ONLY; readback is structural",
            "raw_to_payload_mapping":"CALLER_DERIVATION_REFERENCE_NOT_INDEPENDENTLY_RECOMPUTED"}


def _validate_benchmark(plan,report):
    _fields(report,"version evidence_lane formal_gate_advanced protocol protocol_sha256 snapshot_sha256 reconciled_at issuances paired_rows comparison_groups target_count issued_target_count skipped_target_ids limitations run_sha256")
    if len(canonical_json(report).encode())>MAX_RECEIPT:raise ValueError("bounded benchmark result")
    c,opt,ts,rev,cut,folds,_=_payload(plan["payload"])
    proto={"version":V3_VERSION,"config":c,"algorithm_options":opt,
           "provenance":plan["payload"]["provenance"],"evidence_lane":"HISTORICAL_ONLY",
           "formal_gate_advanced":False,"score_contract":"V2 same representation proper score; no cross-kind pooling"}
    def without(x,k):return {a:b for a,b in x.items() if a!=k}
    if (report["version"]!=V3_VERSION or report["evidence_lane"]!="HISTORICAL_ONLY"
        or report["formal_gate_advanced"] is not False or report["protocol"]!=proto
        or report["limitations"]!="Offline declared chronology, no independent timestamp/holdout, no automatic selection or formal gate."
        or report["protocol_sha256"]!=fingerprint(proto) or report["reconciled_at"]!=cut
        or report["snapshot_sha256"]!=fingerprint({"targets":ts,"observations":[r for tid in sorted(rev) for r in rev[tid]]})
        or report["run_sha256"]!=fingerprint(without(report,"run_sha256"))):
        raise ValueError("V3 run binding mismatch")
    expected_sources=[]
    for f in folds:
        for t in f["test"]:
            src={"target":t,"provenance":proto["provenance"],"train":[],"development":[],"excluded":[],
                 "raw_boundary":{"development_start":f["development_start"],"origin":f["origin"]}}
            for part,edge in (("train",f["development_start"]),("development",f["origin"])):
                for old in f[part]:
                    if _key(old)!=_key(t):continue
                    row,err=_admit(old,rev,edge)
                    if row is not None:src[part].append(row)
                    else:src["excluded"].append({"target_id":old["target_id"],"partition":part,"reason":err})
            expected_sources.append(src)
    if (type(report["issuances"]) is not list or len(report["issuances"])!=len(expected_sources)
        or report["target_count"]!=len(ts) or report["issued_target_count"]!=len(expected_sources)
        or report["skipped_target_ids"]!=sorted({t["target_id"] for t in ts}-{s["target"]["target_id"] for s in expected_sources})):
        raise ValueError("V3 complete issuance roster mismatch")
    pairs=[]; attempted=0
    for issuance,src in zip(report["issuances"],expected_sources):
        _fields(issuance,"source source_sha256 forecasts issuance_sha256")
        if (issuance["source"]!=src or issuance["source_sha256"]!=fingerprint(src)
                or issuance["issuance_sha256"]!=fingerprint(without(issuance,"issuance_sha256"))):
            raise ValueError("V3 source lineage mismatch")
        av=_verify_source(src,rev,verify_fit_catalog=True)
        roster=[BASELINE,*c["candidates"]];ww=issuance["forecasts"]
        if type(ww) is not list or len(ww)!=len(roster):raise ValueError("V3 forecast roster")
        ps=[]
        for w,name in zip(ww,roster):
            _fields(w,"prediction actual_model attempted_fit_count failure_reason")
            p=verify_prediction(w["prediction"]);_verify_model(w,p,src)
            if (p["target"]!=src["target"] or p["candidate_id"]!=name
                    or p["baseline_id"]!=BASELINE or p["source_sha256"]!=issuance["source_sha256"]
                    or p["available_at"]!=av or p["protocol_sha256"]!=report["protocol_sha256"]
                    or p["code_sha256"]!=plan["code_sha256"] or p["formal_gate_advanced"] is not False
                    or p["evidence_lane"]!="HISTORICAL_ONLY"):
                raise ValueError("V3 prediction binding mismatch")
            if w["attempted_fit_count"]>c["max_fit_attempts"]:raise ValueError("forecast exceeded fit bound")
            attempted+=w["attempted_fit_count"]; ps.append(p)
        base,p=ps
        if base["state"]=="BASELINE" or (p["state"]=="BASELINE" and
                (p["distribution"]!=base["distribution"] or ww[1]["actual_model"]!=ww[0]["actual_model"])):
            raise ValueError("invalid V3 fallback")
        t=src["target"]; r=_visible(rev,t,cut,inclusive=True) if cut>=t["target_end"] else None
        y=r["label"] if r else None
        b,be=_loss(base,y);a,ae=_loss(p,y);paired=a is not None and b is not None
        pairs.append({"target_id":t["target_id"],"series_id":t["series_id"],"target_definition":t["target_definition"],
            "origin":t["origin"],"target_end":t["target_end"],"horizon_seconds":t["horizon_seconds"],
            "representation":t["spec"]["kind"],"shape_sha256":fingerprint(t["spec"]),
            "metric":primary_metric(t["spec"]),"candidate_id":p["candidate_id"],"baseline_id":BASELINE,
            "candidate_state":p["state"],"candidate_reason":p["reason"],"baseline_state":base["state"],
            "outcome_status":"RESOLVED" if y is not None else "UNKNOWN","outcome":y,
            "revision_id":r["revision_id"] if r else None,"label_available_at":r["available_at"] if r else None,
            "candidate_loss":a if paired else None,"baseline_loss":b if paired else None,"paired":paired,"loss_error":ae or be})
    if (attempted>plan["fit_reservation"] or report["paired_rows"]!=pairs
            or report["comparison_groups"]!=summarize_pairs(pairs,c["candidates"])):
        raise ValueError("V3 pair/score/budget mismatch")
    # This proves structure, available-row lineage and score arithmetic; not
    # model fit authenticity against a fully malicious re-sealed ledger.
    return attempted


def _mode(report):
    pairs=report["paired_rows"]; matched=[r for r in pairs if r["paired"]]
    if not matched:return "INSUFFICIENT_EVIDENCE"
    if any(r["candidate_state"]!="PREDICT" for r in pairs):return "FALLBACK_REASON_DIAGNOSTIC"
    difference=sum(r["candidate_loss"]-r["baseline_loss"] for r in matched)
    return "ADVERSE_REGIME_DIAGNOSTIC" if difference>=0 else "POSITIVE_FRAGILITY_DIAGNOSTIC"


def _diagnose(report,mode):
    if mode!=_mode(report):raise ValueError("child mode contradicts parent evidence")
    pairs=report["paired_rows"]; matched=[r for r in pairs if r["paired"]]
    def group(rows):
        paired=[r for r in rows if r["paired"]]
        diffs=[r["candidate_loss"]-r["baseline_loss"] for r in paired]
        return {"requested":len(rows),"paired":len(paired),"adverse":sum(d>0 for d in diffs),
                "mean_difference":sum(diffs)/len(diffs) if diffs else None}
    mid=len(pairs)//2
    worst=max(matched,key=lambda r:(r["candidate_loss"]-r["baseline_loss"],r["target_id"])) if matched else None
    return {"mode":mode,"analysis_lane":"POSTHOC_SAME_COHORT_DIAGNOSTIC_NOT_CONFIRMATION",
            "parent_run_sha256":report["run_sha256"],"overall":group(pairs),
            "early":group(pairs[:mid]),"late":group(pairs[mid:]),
            "by_outcome":{str(y):group([r for r in pairs if r["outcome"]==y]) for y in (0,1)},
            "fallback_reasons":dict(sorted(Counter(r["candidate_reason"] or "NO_REASON" for r in pairs if r["candidate_state"]!="PREDICT").items())),
            "worst_pair":None if worst is None else {k:worst[k] for k in ("target_id","origin","candidate_loss","baseline_loss")},
            "verified_cause":False,
            "next_question":"fresh source preregistered transfer; retain baseline pending independent evidence" if mode=="POSITIVE_FRAGILITY_DIAGNOSTIC" else
                "inspect missing evidence or independently test regime mechanism; do not retune on this cohort",
            "falsification":"fresh predeclared paired evaluation does not improve matched proper loss",
            "formal_gate_advanced":False}


def _memory_receipt(plan,report,child,parent_ids):
    from .mathematics import binary_brier,binary_log_loss
    matched={p["target_id"]:p for p in report["paired_rows"] if p["paired"]}
    ys=[]; bp=[]; cp=[]; models=[]; bases=[]
    for i in report["issuances"]:
        tid=i["source"]["target"]["target_id"]
        if tid not in matched:continue
        base,candidate=[w["prediction"] for w in i["forecasts"]]
        ys.append(matched[tid]["outcome"]);bp.append(base["distribution"]["p"]);cp.append(candidate["distribution"]["p"])
        bases.append(base["model_sha256"]);models.append(candidate["model_sha256"])
    scores=None if not ys else {"baseline":{"brier":binary_brier(bp,ys),"log_loss":binary_log_loss(bp,ys,epsilon=1e-12)},
                                  "candidate":{"brier":binary_brier(cp,ys),"log_loss":binary_log_loss(cp,ys,epsilon=1e-12)}}
    disposition="INSUFFICIENT_DATA" if scores is None else ("PROMISING_UNCERTAIN" if scores["candidate"]["brier"]<scores["baseline"]["brier"] else "RETAIN_BASE_STOP")
    aggregate=seal_exploratory_receipt({"kind":"binary","protocol_sha256":plan["protocol_sha256"],"source_sha256":plan["source"]["payload_sha256"],
         "model_sha256":fingerprint(models),"baseline_sha256":fingerprint(bases),"scores":scores,"paired_bootstrap_ci":None,
         "paired_count":len(ys),"adverse_count":child["overall"]["adverse"],"trial_count":1,
         "disposition":disposition,"formal_gate_advanced":False})
    return {"memory_input_sha256":plan["memory"]["memory_sha256"],"parent_receipt_ids":parent_ids,
            "receipt":aggregate,"observation":child,"provenance":"LOCAL_BATCH_RECEIPT_CHAIN_NOT_GLOBAL_MEMORY_MUTATION",
            "retrieval_key":fingerprint({"protocol":plan["protocol_sha256"],"run":report["run_sha256"],"child":fingerprint(child)})}

def _parents(state,job):
    by_receipt={r["receipt_id"]:r for r in state["receipts"].values()}
    try:return [by_receipt[i] for i in job["parent_receipt_ids"]]
    except KeyError as e:raise ValueError("missing parent receipt") from e


def _benchmark_parent(state):
    return next(r["result"] for r in state["receipts"].values() if r["handler"]=="BENCHMARK_V3")


def _execute(plan,state,job):
    kind=job["handler"];parents=_parents(state,job)
    if kind=="VERIFY_DATA":return _source_report(plan)
    if kind=="PROFILE":return _profile(plan)
    if kind=="BENCHMARK_V3":return run_v3(plan["payload"])
    if kind=="DIAGNOSE_POSTHOC":return _diagnose(parents[0]["result"],job["mode"])
    if kind=="MEMORY":return _memory_receipt(plan,_benchmark_parent(state),parents[0]["result"],job["parent_receipt_ids"])
    raise ValueError("unregistered executor")


def _validate_result(plan,state,job,result):
    kind=job["handler"];parents=_parents(state,job)
    if kind=="BENCHMARK_V3":return _validate_benchmark(plan,result)
    # Pure deterministic readback, never invoke a handler/effect or refit.
    expected=(_source_report(plan) if kind=="VERIFY_DATA" else
              _profile(plan) if kind=="PROFILE" else
              _diagnose(parents[0]["result"],job["mode"]) if kind=="DIAGNOSE_POSTHOC" else
              _memory_receipt(plan,_benchmark_parent(state),parents[0]["result"],job["parent_receipt_ids"]) if kind=="MEMORY" else None)
    if expected is None or canonical_json(expected)!=canonical_json(result):
        raise ValueError("invalid deterministic child receipt")
    return 0


def _next_job(plan,completed_receipt):
    k=completed_receipt["handler"];pid=completed_receipt["receipt_id"]
    if k=="VERIFY_DATA":return _job(plan,"PROFILE",[pid],"TRAIN_ONLY")
    if k=="PROFILE":return _job(plan,"BENCHMARK_V3",[pid],"SYNTHETIC_FIXTURE" if plan["source"]["mode"]=="SYNTHETIC_FIXTURE_ONLY" else "DEPENDENT_PUBLIC_RETROSPECTIVE")
    if k=="BENCHMARK_V3":return _job(plan,"DIAGNOSE_POSTHOC",[pid],_mode(completed_receipt["result"]))
    if k=="DIAGNOSE_POSTHOC":return _job(plan,"MEMORY",[pid,*completed_receipt["parent_receipt_ids"]],"LOCAL_MEMORY_PROJECTION")
    if k=="MEMORY":return None
    raise ValueError("unexpected completed handler")


def _seal_receipt(plan,state,job,result,elapsed_ms):
    _int(elapsed_ms,0,job["seconds"]*1000)
    attempted=_validate_result(plan,state,job,result)
    body={"version":"APE.SupervisedResearchReceipt.v1","batch_sha256":plan["batch_sha256"],
          "job_id":job["job_id"],"handler":job["handler"],"mode":job["mode"],
          "parent_receipt_ids":job["parent_receipt_ids"],"dataset_sha256":job["dataset_sha256"],
          "protocol_sha256":job["protocol_sha256"],"elapsed_ms":elapsed_ms,"attempted_fits":attempted,
          "result":result,"formal_gate_advanced":False}
    if len(canonical_json(body).encode())>MAX_RECEIPT:raise ValueError("bounded receipt exceeded")
    return {**body,"receipt_id":fingerprint(body)}


def _now_ns():return time.time_ns()


def _state(conn,*,historical_code_sha256=None):
    _schema_check(conn)
    rows=conn.execute("SELECT id,payload,digest FROM loop_manifest").fetchall()
    if len(rows)!=1 or rows[0][0]!=1:raise ValueError("missing or duplicate manifest")
    _,raw,digest=rows[0]
    if type(raw) is not str or len(raw.encode())>MAX_PLAN_BYTES:raise ValueError("invalid plan size")
    plan=_verify_plan(parse_json(raw),historical_code_sha256=historical_code_sha256)
    if raw!=canonical_json(plan) or digest!=plan["batch_sha256"]:raise ValueError("manifest mismatch")
    duplicate=plan["ranking"]["proposals"][0]["status"]=="DUPLICATE_REVIEW_EXISTING"
    no_novelty=not plan["proposal"]["material_novelty"]
    first=None if duplicate or no_novelty else _job(plan,"VERIFY_DATA",[],"LOCAL_INPUT_INTEGRITY")
    state={"jobs":{} if first is None else {first["job_id"]:first},"statuses":{} if first is None else {first["job_id"]:"READY"},
           "receipts":{},"spent":{"jobs":0,"fits":0,"seconds":0},"paused":False,
           "lease":None,"last":digest,"event_count":0,"duplicate":duplicate,"no_novelty":no_novelty,"unknown":None}
    events=conn.execute("SELECT seq,payload,digest FROM loop_events ORDER BY seq LIMIT 65").fetchall()
    if len(events)>64:raise ValueError("event capacity exceeded")
    for i,(seq,payload,ed) in enumerate(events,1):
        if type(payload) is not str or len(payload.encode())>MAX_RECEIPT+4096:raise ValueError("event size")
        b=parse_json(payload);_fields(b,"seq batch_sha256 hypothesis_id kind data previous_sha256")
        if type(seq) is not int or type(b["seq"]) is not int or seq!=i or b["seq"]!=i or b["batch_sha256"]!=digest or b["previous_sha256"]!=state["last"] or ed!=fingerprint(b) or payload!=canonical_json(b):
            raise ValueError("invalid event chain")
        jid=b["hypothesis_id"]; kind=b["kind"];d=b["data"]
        if kind in ("PAUSE","RESUME"):
            _fields(d,"reason");_text(d["reason"])
            if jid!="SUPERVISOR" or state["paused"]==(kind=="PAUSE"):raise ValueError("invalid pause transition")
            state["paused"]=kind=="PAUSE"
        else:
            if jid not in state["jobs"]:raise ValueError("unknown job")
            job=state["jobs"][jid]
            if kind=="START":
                _fields(d,"token started_ns expires_ns")
                _digest(d["token"]);_int(d["started_ns"],1,10**21);_int(d["expires_ns"],1,10**21)
                if (state["paused"] or state["lease"] is not None or state["statuses"][jid]!="READY"
                        or d["expires_ns"]!=d["started_ns"]+(job["seconds"]+TIME_GRACE)*10**9):
                    raise ValueError("invalid or conflicting lease")
                charge={"jobs":1,"fits":job["fit_units"],"seconds":job["seconds"]}
                for k,v in charge.items():
                    state["spent"][k]+=v
                    if state["spent"][k]>plan["budget"][k]:raise ValueError("budget exceeded")
                state["statuses"][jid]="STARTED";state["lease"]={"job_id":jid,**d}
            elif kind in ("COMPLETE","UNKNOWN_EFFECT"):
                lease=state["lease"]
                if lease is None or lease["job_id"]!=jid or state["statuses"][jid]!="STARTED":
                    raise ValueError("no active lease")
                if kind=="COMPLETE":
                    _fields(d,"token finished_ns receipt child");_int(d["finished_ns"],1,10**21)
                    if d["token"]!=lease["token"] or not lease["started_ns"]<=d["finished_ns"]<=lease["expires_ns"]:
                        raise ValueError("stale or late completion")
                    r=d["receipt"]
                    rebuilt=_seal_receipt(plan,state,job,r["result"],r["elapsed_ms"])
                    if canonical_json(r)!=canonical_json(rebuilt):raise ValueError("invalid receipt binding")
                    expected=_next_job(plan,r)
                    if d["child"]!=expected:raise ValueError("derived child mismatch")
                    state["receipts"][jid]=r;state["statuses"][jid]="COMPLETED"
                    if expected is not None:
                        kid=expected["job_id"]
                        if kid in state["jobs"] or len(state["jobs"])>=MAX_JOBS:raise ValueError("duplicate job")
                        state["jobs"][kid]=expected;state["statuses"][kid]="READY"
                else:
                    _fields(d,"token observed_ns reason");_int(d["observed_ns"],1,10**21)
                    if d["token"]!=lease["token"] or d["observed_ns"]<lease["started_ns"] or d["reason"] not in (
                            "EXPIRED_UNRESOLVED_LEASE_NO_REPLAY","EXECUTOR_OR_RECEIPT_FAILURE_NO_REPLAY","COOPERATIVE_TIME_CAP_EXCEEDED_NO_REPLAY"):
                        raise ValueError("invalid unknown effect")
                    if d["reason"]=="EXPIRED_UNRESOLVED_LEASE_NO_REPLAY" and d["observed_ns"]<lease["expires_ns"]:
                        raise ValueError("live lease cannot be recovered")
                    state["statuses"][jid]="UNKNOWN_EFFECT";state["unknown"]=d["reason"]
                state["lease"]=None
            else:raise ValueError("unknown event")
        state["last"]=ed;state["event_count"]=i
    return plan,state


def _commit_event(conn,plan,state,jid,kind,data):
    if state["event_count"]>=64:raise ValueError("bounded event chain exhausted")
    _append(conn,plan,state,jid,kind,data)
    _state(conn)  # validate new event before commit


def _can_reserve(plan,state,job):
    charge={"jobs":1,"fits":job["fit_units"],"seconds":job["seconds"]}
    return all(state["spent"][k]+v<=plan["budget"][k] for k,v in charge.items())


def _checkpoint(plan,s):
    ready=[job for jid,job in s["jobs"].items() if s["statuses"][jid]=="READY"]
    stop=("DUPLICATE_REVIEW_ONLY" if s["duplicate"] else "NO_MATERIAL_NOVELTY_REVIEW_ONLY" if s["no_novelty"] else "UNKNOWN_EFFECT_REQUIRES_RECONCILIATION" if s["unknown"]
          else "PAUSED" if s["paused"] else "ACTIVE_OR_EXPIRED_LEASE" if s["lease"] else
          "ELIGIBLE_OFFLINE_WORK" if any(_can_reserve(plan,s,j) for j in ready)
          else "BUDGET_EXHAUSTED" if ready else "NO_ELIGIBLE_WORK")
    items=[]
    for jid,j in s["jobs"].items():
        receipt=s["receipts"].get(jid)
        items.append({**j,"status":s["statuses"][jid],"receipt_id":None if receipt is None else receipt["receipt_id"],
                      "attempted_fits":None if receipt is None else receipt["attempted_fits"]})
    body={"version":VERSION,"batch_sha256":plan["batch_sha256"],"protocol_sha256":plan["protocol_sha256"],
          "source_sha256":plan["source"]["payload_sha256"],"source_mode":plan["source"]["mode"],
          "memory_sha256":plan["memory"]["memory_sha256"],"ranking_status":plan["ranking"]["proposals"][0]["status"],
          "budget":plan["budget"],"spent":s["spent"],"remaining":{k:plan["budget"][k]-v for k,v in s["spent"].items()},
          "items":items,"paused":s["paused"],"lease":s["lease"],"event_count":s["event_count"],
          "last_event_sha256":s["last"],"stop_reason":stop,"unknown_reason":s["unknown"],
          "profile_decision_sha256":next((r["result"]["routing"]["decision_sha256"] for r in s["receipts"].values() if r["handler"]=="PROFILE" and r["result"]["routing"] is not None),None),
          "benchmark_run_sha256":next((r["result"]["run_sha256"] for r in s["receipts"].values() if r["handler"]=="BENCHMARK_V3"),None),
          "integrity_scope":"STRUCTURAL_LOCAL_READBACK_NOT_EXTERNAL_ATTESTATION",
          "formal_gate_advanced":False,"external_effects_authorized":False}
    return {**body,"checkpoint_sha256":fingerprint(body)}


def _require_pin(plan,s,expected_checkpoint):
    # Pin supplied by the caller from an earlier independently retained
    # checkpoint; the local DB alone cannot attest its own authenticity.
    if expected_checkpoint is None:
        if plan["source"]["mode"]!="SYNTHETIC_FIXTURE_ONLY":
            raise ValueError("public batch requires externally retained checkpoint pin")
        return
    if _digest(expected_checkpoint)!=_checkpoint(plan,s)["checkpoint_sha256"]:
        raise ValueError("checkpoint pin mismatch")


def read_checkpoint(path):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN");p,s=_state(conn)
    return _checkpoint(p,s)


def _ledger_sha(path):
    path=_regular_db(path)
    with path.open("rb") as f:raw=f.read(MAX_DB_BYTES+1)
    if len(raw)>MAX_DB_BYTES:raise ValueError("historical ledger exceeds bound")
    return hashlib.sha256(raw).hexdigest()


def verify_pinned_receipts(path,*,expected_checkpoint_sha256,expected_decision_sha256,expected_run_sha256,expected_historical_code_sha256=None,expected_historical_ledger_sha256=None):
    """Read-only exact pin validation, including older code when explicitly pinned.

    Historical mode reconstructs the old manifest with only its supplied code
    fingerprint and validates it using current strict source rules. It cannot
    be used by reservation/control methods, never fits, and does not attest
    execution under the current code.
    """
    path=_regular_db(path)
    if (expected_historical_code_sha256 is None)!=(expected_historical_ledger_sha256 is None):
        raise ValueError("historical readback requires both exact ledger and code pins")
    if expected_historical_ledger_sha256 is not None:
        _digest(expected_historical_code_sha256);_digest(expected_historical_ledger_sha256)
        if _ledger_sha(path)!=expected_historical_ledger_sha256:raise ValueError("historical ledger pin mismatch")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=10)) as conn,conn:
        conn.execute("PRAGMA query_only=ON");conn.execute("BEGIN")
        p,s=_state(conn,historical_code_sha256=expected_historical_code_sha256)
        _require_pin(p,s,_digest(expected_checkpoint_sha256)); cp=_checkpoint(p,s)
        if (cp["profile_decision_sha256"]!=_digest(expected_decision_sha256)
                or cp["benchmark_run_sha256"]!=_digest(expected_run_sha256)):
            raise ValueError("external decision or benchmark report pin mismatch")
    if expected_historical_ledger_sha256 is not None and _ledger_sha(path)!=expected_historical_ledger_sha256:
        raise ValueError("historical ledger changed during readback")
    return {"checkpoint_sha256":cp["checkpoint_sha256"],"profile_decision_sha256":cp["profile_decision_sha256"],
            "benchmark_run_sha256":cp["benchmark_run_sha256"],"historical_code_sha256":expected_historical_code_sha256,
            "historical_ledger_sha256":expected_historical_ledger_sha256,
            "scope":"MATCHES_CALLER_SUPPLIED_PINS_NOT_TIME_ATTESTATION"}
def read_receipts(path):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN")
        _,s=_state(conn)
    return list(s["receipts"].values())


def _reserve(path,expected_checkpoint=None,*,internal=False):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        plan,s=_state(conn)
        if not internal:_require_pin(plan,s,expected_checkpoint)
        if s["paused"] or s["lease"] or s["unknown"]:return None
        for jid,j in s["jobs"].items():
            if s["statuses"][jid]!="READY" or not _can_reserve(plan,s,j):continue
            now=_now_ns();d={"token":fingerprint({"uuid":uuid.uuid4().hex}),"started_ns":now,
                            "expires_ns":now+(j["seconds"]+TIME_GRACE)*10**9}
            _commit_event(conn,plan,s,jid,"START",d)
            return plan,s,j,d
    return None


def _finish(path,job,lease,result,elapsed_ms,failed=False):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        plan,s=_state(conn)
        if s["lease"] is None or s["lease"]["token"]!=lease["token"]:
            raise ValueError("lease no longer active; no replay")
        jid=job["job_id"];now=max(_now_ns(),lease["started_ns"])
        if failed or elapsed_ms>job["seconds"]*1000 or now>lease["expires_ns"]:
            reason="EXECUTOR_OR_RECEIPT_FAILURE_NO_REPLAY" if failed else "COOPERATIVE_TIME_CAP_EXCEEDED_NO_REPLAY"
            _commit_event(conn,plan,s,jid,"UNKNOWN_EFFECT",{"token":lease["token"],"observed_ns":now,"reason":reason})
        else:
            try:r=_seal_receipt(plan,s,job,result,elapsed_ms)
            except (ValueError,TypeError,KeyError,ArithmeticError,RecursionError):
                _commit_event(conn,plan,s,jid,"UNKNOWN_EFFECT",{"token":lease["token"],"observed_ns":now,"reason":"EXECUTOR_OR_RECEIPT_FAILURE_NO_REPLAY"})
                return
            _commit_event(conn,plan,s,jid,"COMPLETE",{"token":lease["token"],"finished_ns":now,"receipt":r,"child":_next_job(plan,r)})


def pause(path,*,expected_checkpoint_sha256=None):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn)
        _require_pin(p,s,expected_checkpoint_sha256)
        if not s["paused"]:_commit_event(conn,p,s,"SUPERVISOR","PAUSE",{"reason":"EXPLICIT_LOCAL_PAUSE"})
    return read_checkpoint(path)


def resume(path,*,expected_checkpoint_sha256=None):
    """Unpause; only expired unresolved reservations become UNKNOWN, never retry."""
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn)
        _require_pin(p,s,expected_checkpoint_sha256)
        lease=s["lease"];now=_now_ns()
        if lease and now>=lease["expires_ns"]:
            _commit_event(conn,p,s,lease["job_id"],"UNKNOWN_EFFECT",{"token":lease["token"],"observed_ns":now,"reason":"EXPIRED_UNRESOLVED_LEASE_NO_REPLAY"})
            p,s=_state(conn)
        if s["paused"]:_commit_event(conn,p,s,"SUPERVISOR","RESUME",{"reason":"EXPLICIT_LOCAL_RESUME"})
    return read_checkpoint(path)


def run_batch(path,*,step_limit=MAX_JOBS,expected_checkpoint_sha256=None):
    _int(step_limit,1,MAX_JOBS)
    for step in range(step_limit):
        reserved=_reserve(path,expected_checkpoint_sha256,internal=step>0)
        if reserved is None:break
        plan,s,j,lease=reserved
        start=time.monotonic_ns()
        try:result=_execute(plan,s,j)
        except Exception:
            _finish(path,j,lease,None,(time.monotonic_ns()-start)//10**6,failed=True)
        else:
            _finish(path,j,lease,result,(time.monotonic_ns()-start)//10**6)
    return read_checkpoint(path)