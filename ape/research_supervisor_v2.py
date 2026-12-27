"""V2 bounded one-batch public historical supervisor. No scheduler or effects.
G1 is explicitly developmental; G3 source access is separately authorized.
Cooperative time/fit reservations, not OS resource isolation or independent PIT.
"""
import os
import time
import uuid
from datetime import datetime,timedelta
from collections import Counter
from contextlib import closing
from pathlib import Path

from .core import canonical_json, fingerprint, parse_json, code_fingerprint
from .research_loop_v3 import _fields, _int, _text, _digest, _connect_existing, _schema_check, _append, MAX_DB_BYTES, MAX_PLAN_BYTES
from .research_supervisor_v1 import _verify_binding, _hash_bytes
from .algorithm_walk_v3 import run as run_v3, configuration
from .algorithm_candidates_v3 import options
from .walk_forward import dataset, walk_forward_folds
from .validation import _utc
from .routing_profile_v1 import _verify_native_report
from .model_registry import BASELINE
from .research_memory import verify_research_memory
from . import research_benchmark_jobs_v1 as tech

VERSION="APE.ResearchSupervisor.v2"
AMEND_VERSION="APE.ResearchSupervisor.v2.amendable.v1"
JOBS=("G1_BENCHMARK","G2_HYPOTHESIS","G3_BENCHMARK","MEMORY")
MAX_FITS=20000
MAX_SECONDS=600
MAX_TARGETS=1000
MAX_REPORT=24*1024*1024
ELIGIBLE=("poisson_bounded","nb_bounded","hurdle_poisson_bounded","count_mixture","seasonal_empirical","recent","development_recent")

def _shape(payload):
    c=configuration(payload["config"]); options(payload["algorithm_options"])
    ts,rev=dataset(payload["targets"],payload["observations"])
    if not 1<=len(ts)<=MAX_TARGETS or len(payload["observations"])>4*MAX_TARGETS:
        raise ValueError("bounded data")
    if any(t["spec"]["kind"]!="count" for t in ts):
        raise ValueError("V2 transfer scope is count targets only")
    if len({t["target_definition"] for t in ts})!=1:
        raise ValueError("one declared count definition; multiple series/horizons allowed")
    if any(n not in ELIGIBLE for n in c["candidates"]):
        raise ValueError("candidate not in V2 count research roster")
    cap=sum(len(f["test"]) for f in walk_forward_folds(ts,c))*(1+len(c["candidates"]))*c["max_fit_attempts"]
    if not 0<cap<=MAX_FITS:raise ValueError("invalid fit reserve")
    shapes=sorted({canonical_json({"spec":t["spec"],"horizon_seconds":t["horizon_seconds"]}) for t in ts})
    return c,ts,cap,shapes

def _binding(payload,binding):
    _verify_binding(payload,binding)
    if binding["mode"]!="PUBLIC_HISTORICAL_LOCAL_BYTES_CHECKED_AT_INIT_NOT_REMOTE_AUTHENTICATED":
        raise ValueError("public source registry required")

def _date(value):
    return datetime.fromisoformat(_utc(value).replace("Z","+00:00"))

def _check_coverage(payload,t):
    # Exact temporal target/revision convention for the predeclared transfer group;
    # other technical V3 groups do not enter selection.
    shape=parse_json(t["shapes"][0])
    group=[x for x in payload["targets"] if x["series_id"]==t["series_id"] and x["horizon_seconds"]==shape["horizon_seconds"] and x["spec"]==shape["spec"]]
    if not group:raise ValueError("missing transfer score group")
    ids={x["target_id"]:x for x in group}
    revisions=[r for r in payload["observations"] if r["target_id"] in ids]
    if len(revisions)!=len(ids) or {r["target_id"] for r in revisions}!=set(ids):raise ValueError("one static revision per target required")
    for x in group:
        if (_date(x["target_start"])!=_date(x["origin"])+timedelta(seconds=t["target_start_offset_seconds"])
            or _date(x["target_end"])!=_date(x["target_start"])+timedelta(seconds=t["target_width_seconds"])
            or x["horizon_seconds"]!=t["target_start_offset_seconds"]+t["target_width_seconds"]):
            raise ValueError("target endpoint/width differs from declared convention")
    for r in revisions:
        target=ids[r["target_id"]]
        if r["revision_id"]!=t["revision_id"] or (r["label"] is None and r["available_at"] is not None) or (
            r["label"] is not None and (r["available_at"] is None or _date(r["available_at"])!=_date(target["target_end"])+timedelta(seconds=t["availability_lag_seconds"]))):
            raise ValueError("revision availability differs from declared convention")

def prepare(payload,source,memory,*,transfer,budget,job_seconds,allow_transform_amendment=False):
    if type(allow_transform_amendment) is not bool:raise ValueError("bool amendment policy required")
    _binding(payload,source);c,ts,cap,shapes=_shape(payload)
    if len(c["candidates"])<2:raise ValueError("G1 needs competing candidates")
    verify_research_memory(memory)
    _fields(transfer,"source_url definition shapes series_id expected_semantics origin_start target_end target_count origin_step_seconds target_start_offset_seconds target_width_seconds availability_lag_seconds revision_id preregistration_ref minimum_pairs min_improvement"+(" expected_source_license expected_availability_verification" if allow_transform_amendment else ""))
    if allow_transform_amendment:
        _text(transfer["expected_source_license"]);_digest(transfer["expected_semantics"]["transformation_id"])
        if transfer["expected_availability_verification"] not in ("RETROSPECTIVE_PROXY","DOCUMENTED_AS_PUBLISHED"):raise ValueError("amendable source requires explicit availability convention")
    for key in ("source_url","definition","series_id","preregistration_ref"):_text(transfer[key])
    _int(transfer["target_count"],1,MAX_TARGETS)
    _int(transfer["origin_step_seconds"],1,366*86400)
    for k in ("target_start_offset_seconds","target_width_seconds","availability_lag_seconds"):_int(transfer[k],1,366*86400)
    _text(transfer["revision_id"])
    _fields(transfer["expected_semantics"],"source_family dataset_id cohort_id target_definition units timezone revision_policy availability_basis frequency transformation_id")
    for val in transfer["expected_semantics"].values():_text(val)
    if not _utc(transfer["origin_start"])<_utc(transfer["target_end"]):raise ValueError("invalid B period")
    _int(transfer["minimum_pairs"],1,MAX_TARGETS)
    x=transfer["min_improvement"]
    if type(x) not in (float,int) or not 0<=x<=1:raise ValueError("invalid relative improvement")
    if (not transfer["source_url"].startswith("https://") or transfer["source_url"]==source["source_url"]
        or transfer["definition"]!=ts[0]["target_definition"] or len(transfer["shapes"])!=1
        or transfer["shapes"][0] not in shapes or not any(t["series_id"]==transfer["series_id"] for t in ts)
        or transfer["expected_semantics"]["target_definition"]!=transfer["definition"]
        or any(transfer["expected_semantics"][k]==source["registry_record"]["semantics"][k] for k in ("source_family","dataset_id"))
        or _utc(transfer["origin_start"])<max(t["target_end"] for t in ts)) :
        raise ValueError("transfer source/semantics not prospectively separated")
    _check_coverage(payload,transfer)
    _fields(budget,"jobs fits seconds")
    _int(budget["jobs"],1,10);_int(budget["fits"],1,MAX_FITS);_int(budget["seconds"],1,MAX_SECONDS)
    _fields(job_seconds," ".join(JOBS))
    for v in job_seconds.values():_int(v,1,MAX_SECONDS)
    body={"version":AMEND_VERSION if allow_transform_amendment else VERSION,"payload":payload,"source":source,"memory":memory,"transfer":transfer,
          "budget":budget,"job_seconds":job_seconds,"code_sha256":code_fingerprint(),"fit_reservation":cap,
          "evidence_lane":"HISTORICAL_DEVELOPMENT_AND_TRANSFER_ONLY","formal_gate_advanced":False}
    if len(canonical_json(body).encode())>MAX_PLAN_BYTES:raise ValueError("plan too large")
    return {**parse_json(canonical_json(body)),"batch_sha256":fingerprint(body)}

def initialize(path,payload,source,memory,*,transfer,budget,job_seconds,raw_path,allow_transform_amendment=False):
    if _hash_bytes(raw_path)!=(source["raw_sha256"],source["raw_size"]):raise ValueError("A raw differs")
    p=prepare(payload,source,memory,transfer=transfer,budget=budget,job_seconds=job_seconds,allow_transform_amendment=allow_transform_amendment)
    path=Path(path).absolute()
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE loop_manifest (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("CREATE TABLE loop_events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("INSERT INTO loop_manifest VALUES (1,?,?)",(canonical_json(p),p["batch_sha256"]))
    return read_checkpoint(path)

def initialize_technical(path,items,budget,*,raw_paths):
    """Fresh technical batch, same ledger schema and one lease, never old migration."""
    p=tech.prepare_jobs(items,budget)
    if set(raw_paths)!={x["name"] for x in items}:raise ValueError("raw input mapping mismatch")
    for x in items:
        if _hash_bytes(raw_paths[x["name"]])!=(x["source"]["raw_sha256"],x["source"]["raw_size"]):raise ValueError("technical raw differs")
    path=Path(path).absolute();fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE loop_manifest (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("CREATE TABLE loop_events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("INSERT INTO loop_manifest VALUES (1,?,?)",(canonical_json(p),p["batch_sha256"]))
    return read_checkpoint(path)

def _job(p,s,kind):
    parents=[s["receipts"][k]["receipt_id"] for k in JOBS[:JOBS.index(kind)]]
    generation={"G1_BENCHMARK":1,"G2_HYPOTHESIS":2,"G3_BENCHMARK":3,"MEMORY":3}[kind]
    cap=p["fit_reservation"] if kind=="G1_BENCHMARK" else s["transfer"]["fit_reservation"] if kind=="G3_BENCHMARK" else 0
    data=p["source"]["payload_sha256"] if generation<3 else s["transfer"]["source"]["payload_sha256"]
    body={"kind":kind,"generation":generation,"parents":parents,"dataset_sha256":data,
          "protocol_sha256":p["batch_sha256"],"fits":cap,"seconds":p["job_seconds"][kind]}
    return {**body,"job_id":fingerprint(body)}

def _benchmark(p,payload,source,report,cap):
    if len(canonical_json(report).encode())>MAX_REPORT:raise ValueError("report too large")
    _verify_native_report(report,payload,source["registry_record"])
    c=configuration(payload["config"]);actual=0
    for i in report["issuances"]:
        for w in i["forecasts"]:
            n=w["attempted_fit_count"]
            if type(n) is not int or not 0<=n<=c["max_fit_attempts"]:raise ValueError("bad attempt count")
            actual+=n
            if w["prediction"]["code_sha256"]!=p["code_sha256"]:raise ValueError("code mismatch")
    if actual>cap:raise ValueError("fit cap exceeded")
    return actual

def _hypothesis(p,report):
    # Every scored G1 case is development data for this transfer question.
    # Use only actual candidate predictions on the same complete paired roster.
    shape=parse_json(p["transfer"]["shapes"][0]); series=p["transfer"]["series_id"]
    rows=[r for r in report["paired_rows"] if r["series_id"]==series and r["horizon_seconds"]==shape["horizon_seconds"] and r["shape_sha256"]==fingerprint(shape["spec"])]
    roster=p["payload"]["config"]["candidates"]
    sets={n:{r["target_id"] for r in rows if r["candidate_id"]==n and r["paired"] and r["candidate_state"]=="PREDICT"} for n in roster}
    allids={r["target_id"] for r in rows if r["outcome_status"]=="RESOLVED" and r["baseline_state"]=="PREDICT"}
    stats=[]
    # Development-only descriptive dispersion and differential loss, never
    # infer a cause or universal overdispersion rule from this one source.
    dispersion=[]
    for i in report["issuances"]:
        yy=[r["label"] for r in i["source"]["train"] if type(r.get("label")) is int]
        if len(yy)>1 and i["source"]["target"]["series_id"]==series and i["source"]["target"]["horizon_seconds"]==shape["horizon_seconds"] and i["source"]["target"]["spec"]==shape["spec"]:
            m=sum(yy)/len(yy);variance=sum((y-m)**2 for y in yy)/(len(yy)-1)
            dispersion.append({"target_id":i["source"]["target"]["target_id"],"n":len(yy),"mean":m,
                               "variance":variance,"variance_mean":variance/m if m else None})
    for n in roster:
        rr=[r for r in rows if r["candidate_id"]==n and r["target_id"] in allids and r["paired"] and r["candidate_state"]=="PREDICT"]
        b=sum(r["baseline_loss"] for r in rr);a=sum(r["candidate_loss"] for r in rr)
        eligible=sets[n]==allids and len(rr)>=p["transfer"]["minimum_pairs"] and b>0
        stats.append({"candidate":n,"paired_actual":len(rr),"complete_common":eligible,"relative_improvement":(b-a)/b if b else None,
                      "adverse":sum(r["candidate_loss"]>r["baseline_loss"] for r in rr),
                      "fallback_or_missing":len(allids)-len(rr)})
    valid=[r for r in stats if r["complete_common"] and r["relative_improvement"]>p["transfer"]["min_improvement"]]
    winner=min(valid,key=lambda r:(-r["relative_improvement"],r["candidate"]))["candidate"] if valid else None
    return {"parent_run":report["run_sha256"],"development_only":True,"stats":stats,"candidate":winner,
            "train_dispersion":dispersion,"mechanism_hypothesis":("Overdispersion may favor NB over empirical but truncation/heterogeneity can reverse advantage" if winner=="nb_bounded" else "A developmental gain may fail on an independent count process; inspect calibration and dispersion"),
            "null":"Candidate does not improve matched empirical count loss on independent B",
            "falsification":"B relative gain not exceeding frozen minimum, incomplete coverage or adverse uncertainty prevents promotion",
            "minimum_pairs":p["transfer"]["minimum_pairs"],"min_improvement":p["transfer"]["min_improvement"],
            "decision":"WAIT_DATA" if winner else "REJECTED_NO_DEVELOPMENT_GAIN"}

def _amendment(p,s,value):
    if p["version"]!=AMEND_VERSION or s["active"] or s["transfer"] or s.get("amendment") or _status(s)!="WAIT_DATA":
        raise ValueError("only fresh amendable manifest before transfer attachment")
    _fields(value,"original_raw_sha256 old_transform_id new_transform_id corrected_source_sha256 corrected_payload_sha256 freeze_checkpoint_sha256 hypothesis_sha256 equivalence_witness_sha256 equivalence_witness_ref amendment_ref")
    for k in ("original_raw_sha256","old_transform_id","new_transform_id","corrected_source_sha256","corrected_payload_sha256",
              "freeze_checkpoint_sha256","hypothesis_sha256","equivalence_witness_sha256"):_digest(value[k])
    for k in ("equivalence_witness_ref","amendment_ref"):
        _text(value[k])
        if not value[k].startswith("https://github.com/") or "#issuecomment-" not in value[k]:raise ValueError("explicit external amendment/witness receipts required")
    h=s["receipts"]["G2_HYPOTHESIS"]["result"]
    if (value["old_transform_id"]!=p["transfer"]["expected_semantics"]["transformation_id"] or value["new_transform_id"]==value["old_transform_id"]
        or value["hypothesis_sha256"]!=fingerprint(h) or value["freeze_checkpoint_sha256"]!=_checkpoint(p,s)["checkpoint_sha256"]):
        raise ValueError("amendment must bind exact frozen transfer and transform-only change")
    return value

def amend_transfer(path,amendment,*,expected_checkpoint_sha256):
    """Record caller-provided independent equivalence witness; not proof of equivalence.

    No old-ledger migration, no raw acquisition, no source or score invocation.
    The exact original raw, corrected payload/source and hypothesis are pinned.
    """
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn);_pin(p,s,expected_checkpoint_sha256)
        x=_amendment(p,s,amendment);_append(conn,p,s,p["batch_sha256"],"AMEND_TRANSFER",x)
    return read_checkpoint(path)

def _transfer(p,s,payload,source,freeze_ref,freeze_checkpoint_sha256,freeze_hypothesis_sha256):
    _text(freeze_ref);_digest(freeze_checkpoint_sha256);_digest(freeze_hypothesis_sha256)
    if not freeze_ref.startswith("https://github.com/") or "#issuecomment-" not in freeze_ref:raise ValueError("explicit external freeze receipt reference required")
    amend=s.get("amendment")
    expected_freeze=amend["freeze_checkpoint_sha256"] if amend else _checkpoint(p,s)["checkpoint_sha256"]
    if freeze_checkpoint_sha256!=expected_freeze:raise ValueError("frozen G2 checkpoint differs")
    semantics=p["transfer"]["expected_semantics"]
    if p["version"]==AMEND_VERSION and (source["license"]!=p["transfer"]["expected_source_license"] or source["registry_record"]["availability_verification"]!=p["transfer"]["expected_availability_verification"]):raise ValueError("amendable source rights/availability drift")
    if amend:
        semantics={**semantics,"transformation_id":amend["new_transform_id"]}
        if (source["raw_sha256"]!=amend["original_raw_sha256"] or fingerprint(source)!=amend["corrected_source_sha256"]
            or fingerprint(payload)!=amend["corrected_payload_sha256"]):raise ValueError("amended source or payload pin differs")
    _binding(payload,source);c,ts,cap,shapes=_shape(payload)
    h=s["receipts"]["G2_HYPOTHESIS"]["result"]
    _check_coverage(payload,p["transfer"])
    if (freeze_hypothesis_sha256!=fingerprint(h) or source["registry_record"]["semantics"]!=semantics
        or len(ts)!=p["transfer"]["target_count"] or any(t["series_id"]!=p["transfer"]["series_id"] for t in ts)
        or any(datetime.fromisoformat(t["origin"].replace("Z","+00:00"))!=datetime.fromisoformat(_utc(p["transfer"]["origin_start"]).replace("Z","+00:00"))+timedelta(seconds=j*p["transfer"]["origin_step_seconds"]) for j,t in enumerate(ts))
        or min(t["origin"] for t in ts)!=_utc(p["transfer"]["origin_start"]) or max(t["target_end"] for t in ts)!=_utc(p["transfer"]["target_end"])
        or set(t["target_id"] for t in ts)&set(t["target_id"] for t in p["payload"]["targets"])
        or payload["observations"]==p["payload"]["observations"]
        or source["source_url"]!=p["transfer"]["source_url"] or source["raw_sha256"]==p["source"]["raw_sha256"]
        or any(source["registry_record"]["semantics"][k]==p["source"]["registry_record"]["semantics"][k] for k in ("source_family","dataset_id"))
        or ts[0]["target_definition"]!=p["transfer"]["definition"] or shapes!=p["transfer"]["shapes"]
        or c["candidates"]!=[h["candidate"]]):raise ValueError("B differs from frozen hypothesis")
    a=p["payload"]
    if payload["algorithm_options"]!=a["algorithm_options"]:raise ValueError("B option drift")
    if {k:v for k,v in c.items() if k!="candidates"}!={k:v for k,v in configuration(a["config"]).items() if k!="candidates"}:raise ValueError("B configuration drift")
    return {"payload":payload,"source":source,"freeze_ref":freeze_ref,
            "hypothesis_sha256":fingerprint(h),"fit_reservation":cap,"freeze_checkpoint_sha256":freeze_checkpoint_sha256}

def _memory(p,s):
    a=s["receipts"]["G1_BENCHMARK"]["result"]; b=s["receipts"]["G3_BENCHMARK"]["result"]
    h=s["receipts"]["G2_HYPOTHESIS"]["result"]
    # B outcome never influences candidate selection.
    r=[x for x in b["paired_rows"] if x["paired"] and x["candidate_state"]=="PREDICT"]
    n=len(b["paired_rows"]); bb=sum(x["baseline_loss"] for x in r); cc=sum(x["candidate_loss"] for x in r)
    gain=(bb-cc)/bb if bb else None
    decision="INSUFFICIENT_DATA" if len(r)<h["minimum_pairs"] or len(r)!=n or gain is None else "PROMISING_UNCERTAIN" if gain>h["min_improvement"] else "RETAIN_BASE_STOP"
    return {"memory_input_sha256":p["memory"]["memory_sha256"],"G1_run":a["run_sha256"],"G3_run":b["run_sha256"],"hypothesis_sha256":fingerprint(h),
            "paired_actual":len(r),"requested_pairs":n,"relative_gain":gain,"adverse":sum(x["candidate_loss"]>x["baseline_loss"] for x in r),
            "decision":decision,"formal_gate_advanced":False,"limitations":"Public retrospective transfer; uncertainty/coverage separate; not independent blind or L4 acceptance"}

def _next(s):
    if s["active"] or s["paused"] or s["terminal"]:return None
    if "G1_BENCHMARK" not in s["receipts"]:return JOBS[0]
    if "G2_HYPOTHESIS" not in s["receipts"]:return JOBS[1]
    if not s["transfer"]:return None
    if "G3_BENCHMARK" not in s["receipts"]:return JOBS[2]
    if "MEMORY" not in s["receipts"]:return JOBS[3]
    return None

def _status(s):
    return s["terminal"] or ("RUNNING" if s["active"] else "PARTIAL" if s["paused"] else "WAIT_DATA" if "G2_HYPOTHESIS" in s["receipts"] and not s["transfer"] else "READY")

def _state(conn):
    _schema_check(conn)
    m=conn.execute("SELECT id,payload,digest FROM loop_manifest").fetchall()
    if len(m)!=1 or m[0][0]!=1:raise ValueError("invalid manifest")
    p=parse_json(m[0][1]);is_tech=p["version"]==tech.VERSION
    expected=tech.prepare_jobs(p["items"],p["budget"]) if is_tech else prepare(p["payload"],p["source"],p["memory"],transfer=p["transfer"],budget=p["budget"],job_seconds=p["job_seconds"],allow_transform_amendment=p["version"]==AMEND_VERSION)
    if p!=expected or m[0][2]!=p["batch_sha256"]:raise ValueError("changed manifest/code")
    s={"last":p["batch_sha256"],"event_count":0,"receipts":{},"active":None,"paused":False,"terminal":None,
       "transfer":None,"jobs":0,"fits":0,"seconds":0,"actual_fits":0,"elapsed_ms":0}
    if is_tech:s=tech.state(p)
    elif p["version"]==AMEND_VERSION:s["amendment"]=None
    for seq,raw,digest in conn.execute("SELECT seq,payload,digest FROM loop_events ORDER BY seq"):
        e=parse_json(raw);_fields(e,"seq batch_sha256 hypothesis_id kind data previous_sha256")
        if seq!=s["event_count"]+1 or e["seq"]!=seq or e["batch_sha256"]!=p["batch_sha256"] or e["previous_sha256"]!=s["last"] or fingerprint(e)!=digest:raise ValueError("event chain mismatch")
        if is_tech:
            tech.apply_event(p,s,e);s["last"]=digest;s["event_count"]=seq;continue
        k=e["kind"];d=e["data"]
        if s["terminal"]:raise ValueError("terminal mutation")
        if k in ("ATTACH","AMEND_TRANSFER","PAUSE","RESUME") and e["hypothesis_id"]!=p["batch_sha256"]:raise ValueError("control identity")
        if k=="UNKNOWN" and (not s["active"] or e["hypothesis_id"]!=s["active"]["job"]["job_id"]):raise ValueError("unknown identity")
        if k=="START":
            nxt=_next(s)
            if nxt is None:raise ValueError("no runnable job")
            job=_job(p,s,nxt);_fields(d,"job lease expiry_ns")
            _text(d["lease"]);_int(d["expiry_ns"],1,2**63-1)
            if d["job"]!=job or e["hypothesis_id"]!=job["job_id"] or not _budget(p,s,job):raise ValueError("invalid reservation")
            s["active"]=d;s["jobs"]+=1;s["fits"]+=job["fits"];s["seconds"]+=job["seconds"]
        elif k=="FINISH":
            _fields(d,"job lease elapsed_ms cpu_ms result receipt_id")
            active=s["active"]
            if not active or d["job"]!=active["job"] or d["lease"]!=active["lease"] or e["hypothesis_id"]!=d["job"]["job_id"]:raise ValueError("finish without exact lease")
            j=d["job"];kind=j["kind"];_int(d["elapsed_ms"],0,j["seconds"]*1000);_int(d["cpu_ms"],0,MAX_SECONDS*1000*32)
            r=d["result"]
            if kind=="G1_BENCHMARK":s["actual_fits"]+=_benchmark(p,p["payload"],p["source"],r,j["fits"])
            elif kind=="G3_BENCHMARK":s["actual_fits"]+=_benchmark(p,s["transfer"]["payload"],s["transfer"]["source"],r,j["fits"])
            elif kind=="G2_HYPOTHESIS" and r!=_hypothesis(p,s["receipts"]["G1_BENCHMARK"]["result"]):raise ValueError("hypothesis mismatch")
            elif kind=="MEMORY" and r!=_memory(p,s):raise ValueError("memory mismatch")
            if d["receipt_id"]!=fingerprint({x:y for x,y in d.items() if x!="receipt_id"}):raise ValueError("receipt mismatch")
            s["receipts"][kind]=d;s["active"]=None;s["elapsed_ms"]+=d["elapsed_ms"]
            if kind=="G2_HYPOTHESIS" and not r["candidate"]:s["terminal"]="REJECTED"
            if kind=="MEMORY":s["terminal"]="COMPLETE"
        elif k=="AMEND_TRANSFER":
            if d!=_amendment(p,s,d):raise ValueError("bad amendment")
            s["amendment"]=d
        elif k=="ATTACH":
            if _status(s)!="WAIT_DATA" or s["active"] or s["transfer"]:raise ValueError("not waiting for B")
            if d!=_transfer(p,s,d["payload"],d["source"],d["freeze_ref"],d["freeze_checkpoint_sha256"],d["hypothesis_sha256"]):raise ValueError("B mismatch")
            s["transfer"]=d
        elif k=="PAUSE":
            if d!={} or s["paused"]:raise ValueError("invalid pause")
            s["paused"]=True
        elif k=="RESUME":
            if d!={} or not s["paused"] or s["active"]:raise ValueError("invalid resume")
            s["paused"]=False
        elif k=="UNKNOWN":
            if not s["active"] or d.get("lease")!=s["active"]["lease"] or set(d)!={"lease","reason"}:raise ValueError("unknown without exact lease")
            _text(d["reason"]);s["active"]=None;s["terminal"]="UNKNOWN"
        elif k=="EXHAUSTED":
            nxt=_next(s)
            if d!={} or nxt is None or _budget(p,s,_job(p,s,nxt)):raise ValueError("invalid exhausted")
            s["terminal"]="EXHAUSTED"
        else:raise ValueError("unknown event")
        s["last"]=digest;s["event_count"]=seq
    return p,s

def _budget(p,s,j):
    b=p["budget"];return s["jobs"]+1<=b["jobs"] and s["fits"]+j["fits"]<=b["fits"] and s["seconds"]+j["seconds"]<=b["seconds"]

def _checkpoint(p,s):
    if p["version"]==tech.VERSION:return tech.checkpoint(p,s)
    body={"version":p["version"],"batch_sha256":p["batch_sha256"],"status":_status(s),"event_count":s["event_count"],"last_event":s["last"],
          "reserved_jobs":s["jobs"],"reserved_fits":s["fits"],"reserved_seconds":s["seconds"],"actual_fits_completed":s["actual_fits"],
          "elapsed_ms_completed":s["elapsed_ms"],"active_job":s["active"],"next_job":_next(s),
          "receipts":{k:r["receipt_id"] for k,r in s["receipts"].items()},
          "hypothesis":s["receipts"].get("G2_HYPOTHESIS",{}).get("result"),
          "transfer_attached":s["transfer"] is not None,"formal_gate_advanced":False}
    if p["version"]==AMEND_VERSION:body["transfer_amendment"]=s["amendment"]
    return {**body,"checkpoint_sha256":fingerprint(body)}

def _pin(p,s,expected):
    if expected!=_checkpoint(p,s)["checkpoint_sha256"]:raise ValueError("external checkpoint pin differs")
def read_checkpoint(path):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN");return _checkpoint(*_state(conn))
def read_receipts(path):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN");return _state(conn)[1]["receipts"]

def attach_transfer(path,payload,source,*,raw_path,freeze_ref,freeze_hypothesis_sha256,expected_checkpoint_sha256,freeze_checkpoint_sha256=None):
    if _hash_bytes(raw_path)!=(source["raw_sha256"],source["raw_size"]):raise ValueError("B raw differs")
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn);_pin(p,s,expected_checkpoint_sha256)
        if p["version"]==tech.VERSION or _status(s)!="WAIT_DATA":raise ValueError("not waiting")
        data=_transfer(p,s,payload,source,freeze_ref,freeze_checkpoint_sha256 or expected_checkpoint_sha256,freeze_hypothesis_sha256);_append(conn,p,s,p["batch_sha256"],"ATTACH",data)
    return read_checkpoint(path)

def pause(path,*,expected_checkpoint_sha256):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn);_pin(p,s,expected_checkpoint_sha256)
        if s["terminal"] or s["paused"] or (p["version"]==tech.VERSION and tech.status(p,s) in ("COMPLETE","EXHAUSTED","PARTIAL")):return _checkpoint(p,s)
        _append(conn,p,s,p["batch_sha256"],"PAUSE",{})
    return read_checkpoint(path)
def resume(path,*,expected_checkpoint_sha256):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn);_pin(p,s,expected_checkpoint_sha256)
        if s["terminal"]:return _checkpoint(p,s)
        if s["active"]:
            if time.time_ns()<=s["active"]["expiry_ns"]:return _checkpoint(p,s)
            _append(conn,p,s,s["active"]["job"]["job_id"],"UNKNOWN",{"lease":s["active"]["lease"],"reason":"expired START; no replay"})
        elif s["paused"]:_append(conn,p,s,p["batch_sha256"],"RESUME",{})
    return read_checkpoint(path)

def run_next(path,*,expected_checkpoint_sha256,resource_observation=None):
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn);_pin(p,s,expected_checkpoint_sha256)
        is_tech=p["version"]==tech.VERSION
        if is_tech:
            job=tech.next_ready(p,s)
            if job is None:return _checkpoint(p,s)
            if resource_observation is not None and tech.resource(resource_observation)!=s["resource"]:
                _append(conn,p,s,p["batch_sha256"],"RESOURCE",resource_observation);p,s=_state(conn)
            if tech.resource_blocked(s["resource"]):return _checkpoint(p,s)
            nxt="TECH_BENCHMARK"
        else:
            if resource_observation is not None:raise ValueError("resource observation only for new technical manifest")
            nxt=_next(s)
            if nxt is None:return _checkpoint(p,s)
            job=_job(p,s,nxt)
        if not _budget(p,s,job):
            _append(conn,p,s,job["job_id"],"EXHAUSTED",{});return _checkpoint(*_state(conn))
        lease=uuid.uuid4().hex;expiry=time.time_ns()+(job["seconds"]+5)*10**9
        _append(conn,p,s,job["job_id"],"START",{"job":job,"lease":lease,"expiry_ns":expiry})
    start=time.monotonic_ns();cpu=time.process_time_ns()
    try:
        if nxt=="TECH_BENCHMARK":result=run_v3(tech._item(p,job)["payload"])
        elif nxt=="G1_BENCHMARK":result=run_v3(p["payload"])
        elif nxt=="G2_HYPOTHESIS":result=_hypothesis(p,s["receipts"]["G1_BENCHMARK"]["result"])
        elif nxt=="G3_BENCHMARK":result=run_v3(s["transfer"]["payload"])
        else:result=_memory(p,s)
        elapsed=(time.monotonic_ns()-start)//10**6;cpums=(time.process_time_ns()-cpu)//10**6
        if elapsed>job["seconds"]*1000:raise TimeoutError("cooperative time exhausted")
        if nxt=="TECH_BENCHMARK":tech.validate_receipt(p,job,result)
        if nxt=="G1_BENCHMARK":_benchmark(p,p["payload"],p["source"],result,job["fits"])
        if nxt=="G3_BENCHMARK":_benchmark(p,s["transfer"]["payload"],s["transfer"]["source"],result,job["fits"])
        receipt={"job":job,"lease":lease,"elapsed_ms":elapsed,"cpu_ms":cpums,"result":result};receipt["receipt_id"]=fingerprint(receipt)
        if Path(path).stat().st_size+len(canonical_json(receipt).encode())>MAX_DB_BYTES:raise ValueError("ledger capacity")
        error=None
    except Exception as exc:
        error=type(exc).__name__+": "+str(exc)[:400]
    with closing(_connect_existing(path)) as conn,conn:
        conn.execute("BEGIN IMMEDIATE");p,s=_state(conn)
        if not s["active"] or s["active"]["lease"]!=lease:return _checkpoint(p,s)
        if time.time_ns()>expiry:error="expired lease; no replay"
        if error:_append(conn,p,s,job["job_id"],"UNKNOWN",{"lease":lease,"reason":error})
        else:_append(conn,p,s,job["job_id"],"FINISH",receipt)
    return read_checkpoint(path)
