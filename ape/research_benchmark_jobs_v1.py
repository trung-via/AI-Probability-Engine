"""Pure bounded technical benchmark jobs for a fresh supervisor manifest.

One local lease, same V3 verifier. No data acquisition or resource service.
Resource samples are caller observations, not OS enforcement or attestation.
"""
from .core import canonical_json, fingerprint, parse_json, code_fingerprint
from .research_loop_v3 import _fields,_int,_text,_digest,MAX_PLAN_BYTES
from .research_supervisor_v1 import _verify_binding
from .algorithm_walk_v3 import configuration
from .algorithm_candidates_v3 import options
from .walk_forward import dataset,walk_forward_folds
from .routing_profile_v1 import _verify_native_report
from .validation import _utc

VERSION="APE.ResearchSupervisor.v2.technical.v1"
MAX_JOBS=10
MAX_FITS=20000
MAX_SECONDS=600
MAX_REPORT=24*1024*1024

def run_intent(payload):
    # Identity of scientific fit intent, not transport/display/receipt labels.
    ts,rev=dataset(payload["targets"],payload["observations"]);c=configuration(payload["config"]);opt=options(payload["algorithm_options"])
    c={**c,"candidates":sorted(c["candidates"])}
    for k in ("fixed_trial_definitions","bounded_count_definitions"):opt[k]=sorted(opt[k])
    rows=[]
    for t in ts:
        body={k:v for k,v in t.items() if k!="target_id"}
        observations=sorted([{"available_at":r["available_at"],"label":r["label"]} for r in rev.get(t["target_id"],[])],key=canonical_json)
        rows.append({"target":body,"observations":observations})
    return fingerprint({"targets":sorted(rows,key=canonical_json),"config":c,"options":opt,"reconciled_at":_utc(payload["reconciled_at"])})

def prepare_jobs(items,budget):
    if type(items) is not list or not 1<=len(items)<=MAX_JOBS:raise ValueError("bounded technical jobs")
    _fields(budget,"jobs fits seconds")
    _int(budget["jobs"],1,MAX_JOBS);_int(budget["fits"],1,MAX_FITS);_int(budget["seconds"],1,MAX_SECONDS)
    jobs={}
    for item in items:
        _fields(item,"name payload source seconds dependencies scope")
        name=_text(item["name"],128)
        if name in jobs:raise ValueError("duplicate job")
        payload=item["payload"];source=item["source"]
        _verify_binding(payload,source)
        if source["mode"]!="PUBLIC_HISTORICAL_LOCAL_BYTES_CHECKED_AT_INIT_NOT_REMOTE_AUTHENTICATED":raise ValueError("exact local source record required")
        if item["scope"] not in ("PUBLIC_HISTORICAL","SYNTHETIC_FIXTURE"):raise ValueError("unknown scope")
        # Fixture registry uses reserved example.invalid URI; never call it public data.
        synthetic=source["source_url"].startswith("https://example.invalid/")
        if synthetic!=(item["scope"]=="SYNTHETIC_FIXTURE"):raise ValueError("fixture/public scope mismatch")
        c=configuration(payload["config"]);options(payload["algorithm_options"])
        ts,_=dataset(payload["targets"],payload["observations"])
        if len(ts)>1000 or len(payload["observations"])>4000:raise ValueError("bounded job data")
        if len({t["target_definition"] for t in ts})!=1 or ts[0]["target_definition"]!=source["registry_record"]["semantics"]["target_definition"]:raise ValueError("one declared source definition per job")
        cap=sum(len(f["test"]) for f in walk_forward_folds(ts,c))*(1+len(c["candidates"]))*c["max_fit_attempts"]
        _int(cap,1,MAX_FITS);seconds=_int(item["seconds"],1,MAX_SECONDS)
        deps=item["dependencies"]
        if type(deps) is not list or any(type(x) is not str for x in deps) or len(set(deps))!=len(deps) or any(x not in jobs for x in deps):raise ValueError("dependencies must precede child")
        # Name is display-only; stable identity binds source, payload, deps & limits.
        body={"payload_sha256":fingerprint(payload),"run_intent_sha256":run_intent(payload),"source_sha256":fingerprint(source),"dependencies":[jobs[d]["job_id"] for d in deps],
              "seconds":seconds,"fits":cap,"scope":item["scope"],"kind":"TECH_BENCHMARK"}
        job={**body,"job_id":fingerprint(body)}
        if any(j["job_id"]==job["job_id"] or j["run_intent_sha256"]==job["run_intent_sha256"] for j in jobs.values()):raise ValueError("duplicate technical research input")
        jobs[name]=job
    body={"version":VERSION,"items":items,"jobs":list(jobs.values()),"budget":budget,
          "code_sha256":code_fingerprint(),"evidence_lane":"TECHNICAL_ONLY","formal_gate_advanced":False}
    if len(canonical_json(body).encode())>MAX_PLAN_BYTES:raise ValueError("plan too large")
    return {**parse_json(canonical_json(body)),"batch_sha256":fingerprint(body)}

def _item(p,j):
    return p["items"][next(i for i,k in enumerate(p["jobs"]) if k["job_id"]==j["job_id"])]

def validate_receipt(p,j,result):
    item=_item(p,j); payload=item["payload"];source=item["source"]
    if len(canonical_json(result).encode())>MAX_REPORT:raise ValueError("report too large")
    _verify_native_report(result,payload,source["registry_record"])
    total=0;c=configuration(payload["config"])
    for i in result["issuances"]:
        for w in i["forecasts"]:
            n=w["attempted_fit_count"];_int(n,0,c["max_fit_attempts"]);total+=n
            if w["prediction"]["code_sha256"]!=p["code_sha256"]:raise ValueError("code mismatch")
    _int(total,0,j["fits"])
    return total

def resource(value):
    _fields(value,"available_workers sampled_free_memory_bytes observation_ref")
    if value["available_workers"] is not None:_int(value["available_workers"],0,32)
    if value["sampled_free_memory_bytes"] is not None:_int(value["sampled_free_memory_bytes"],0,2**63-1)
    if value["observation_ref"] is not None:_text(value["observation_ref"])
    if any(value[k] is not None for k in ("available_workers","sampled_free_memory_bytes")) and not value["observation_ref"]:raise ValueError("resource sample needs observation reference")
    return value

def resource_blocked(value):
    return value["available_workers"]==0 or value["sampled_free_memory_bytes"]==0

def available(p,s,j):
    b=p["budget"];return s["jobs"]+1<=b["jobs"] and s["fits"]+j["fits"]<=b["fits"] and s["seconds"]+j["seconds"]<=b["seconds"]

def next_ready(p,s):
    if s["active"] or s["paused"]:return None
    prior=set(s["receipts"]);failed=set(s["failures"])
    for j in p["jobs"]:
        if j["job_id"] in prior|failed or not set(j["dependencies"])<=prior:continue
        if available(p,s,j):return j
    return None

def status(p,s):
    if s["active"]:return "RUNNING"
    if s["paused"]:return "PARTIAL"
    done=len(s["receipts"]);bad=len(s["failures"])
    if done==len(p["jobs"]):return "COMPLETE"
    if next_ready(p,s):
        return "WAIT_RESOURCE" if resource_blocked(s["resource"]) else "READY"
    return "PARTIAL" if bad else "EXHAUSTED"

def state(p):
    return {"last":p["batch_sha256"],"event_count":0,"receipts":{},"failures":{},"active":None,"paused":False,"terminal":None,
        "jobs":0,"fits":0,"seconds":0,"actual_fits":0,"elapsed_ms":0,
        "resource":{"available_workers":None,"sampled_free_memory_bytes":None,"observation_ref":None}}

def checkpoint(p,s):
    nxt=next_ready(p,s)
    body={"version":VERSION,"batch_sha256":p["batch_sha256"],"status":status(p,s),"event_count":s["event_count"],"last_event":s["last"],
          "reserved_jobs":s["jobs"],"reserved_fits":s["fits"],"reserved_seconds":s["seconds"],"actual_fits_completed":s["actual_fits"],
          "elapsed_ms_completed":s["elapsed_ms"],"active_job":s["active"],"next_job":nxt,
          "receipts":{k:r["receipt_id"] for k,r in s["receipts"].items()},"failures":s["failures"],"resource_observation":s["resource"],
          "hard_os_cap":False,"formal_gate_advanced":False}
    return {**body,"checkpoint_sha256":fingerprint(body)}

def apply_event(p,s,e):
    k=e["kind"];d=e["data"];jid=e["hypothesis_id"]
    if status(p,s) in ("COMPLETE","EXHAUSTED") or (status(p,s)=="PARTIAL" and not s["paused"]):raise ValueError("terminal technical mutation")
    if k in ("RESOURCE","PAUSE","RESUME") and jid!=p["batch_sha256"]:raise ValueError("control identity")
    if k=="RESOURCE":
        if s["active"] or s["paused"] or resource(d)==s["resource"]:raise ValueError("nonmaterial resource update")
        s["resource"]=d
    elif k=="START":
        _fields(d,"job lease expiry_ns")
        _text(d["lease"]);_int(d["expiry_ns"],1,2**63-1)
        job=next_ready(p,s)
        if job is None or resource_blocked(s["resource"]) or job!=d["job"] or jid!=job["job_id"]:raise ValueError("technical start not eligible")
        s["active"]=d;s["jobs"]+=1;s["fits"]+=job["fits"];s["seconds"]+=job["seconds"]
    elif k=="FINISH":
        _fields(d,"job lease elapsed_ms cpu_ms result receipt_id")
        a=s["active"];j=d["job"]
        if not a or j!=a["job"] or d["lease"]!=a["lease"] or jid!=j["job_id"]:raise ValueError("finish without lease")
        _int(d["elapsed_ms"],0,j["seconds"]*1000);_int(d["cpu_ms"],0,MAX_SECONDS*1000*32)
        if d["receipt_id"]!=fingerprint({x:y for x,y in d.items() if x!="receipt_id"}):raise ValueError("bad receipt digest")
        s["actual_fits"]+=validate_receipt(p,j,d["result"]);s["elapsed_ms"]+=d["elapsed_ms"]
        s["receipts"][jid]=d;s["active"]=None
    elif k=="UNKNOWN":
        _fields(d,"lease reason");a=s["active"];_text(d["reason"])
        if not a or jid!=a["job"]["job_id"] or a["lease"]!=d["lease"]:raise ValueError("unknown without lease")
        s["failures"][jid]=d;s["active"]=None
    elif k=="PAUSE":
        if d!={} or s["paused"]:raise ValueError("bad pause")
        s["paused"]=True
    elif k=="RESUME":
        if d!={} or not s["paused"] or s["active"]:raise ValueError("bad resume")
        s["paused"]=False
    else:raise ValueError("unsupported technical event")
