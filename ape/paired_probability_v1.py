"""Same-event retrospective paired projection; native receipt is the authority."""
from datetime import datetime,date,timedelta
import math
import random
from statistics import mean
from .core import fingerprint,code_fingerprint

VERSION="APE.QuestionPairedProbability.v1"
PREREG="https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8159005747"
SEED=390
BLOCK=4

class PairUnavailable(ValueError):
    pass

def _fail(reason):
    raise PairUnavailable(reason)

def _time(value):
    try:
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        if t.utcoffset()!=timedelta(0):
            _fail("PAIR_TIMEZONE_MISMATCH")
        return t
    except (TypeError,ValueError,AttributeError):
        _fail("PAIR_TIME_INVALID")

def _number(value):
    if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value) or not 0<=value<=1:
        _fail("PAIR_PROBABILITY_INVALID")
    return float(value)

def _distribution(wrapper,model):
    pred=wrapper["prediction"]
    if pred["candidate_id"]!=model or pred["state"]!="PREDICT":
        _fail("PAIR_MODEL_UNAVAILABLE")
    dist=pred["distribution"]
    if not isinstance(dist,dict) or dist.get("kind")!="binary" or "p" not in dist:
        _fail("PAIR_DISTRIBUTION_MISMATCH")
    return _number(dist["p"])

def _target(t,event):
    definition="Q2:"+fingerprint({k:v for k,v in event.items() if k!="origin"})
    origin=_time(t["origin"])
    h=event["horizon"]
    if (t["series_id"]!=event["place"] or t["target_definition"]!=definition
            or t["spec"]!={"kind":"binary"} or t["horizon_seconds"]!=(h+1)*86400
            or _time(t["target_start"])!=origin+timedelta(days=1)
            or _time(t["target_end"])!=origin+timedelta(days=h+1)):
        _fail("PAIR_EVENT_TARGET_MISMATCH")
    return origin

def _history_source(issuance,event,query,code):
    source=issuance["source"]
    origin=_target(source["target"],event)
    if origin>query:
        _fail("PAIR_FUTURE_ISSUANCE")
    for k in ("train","development"):
        for row in source[k]:
            before=_target(row["target"],event)
            if (before>=origin or _time(row["target"]["target_end"])>origin
                    or _time(row["available_at"])>origin or type(row["label"]) is not int
                    or row["label"] not in (0,1)):
                _fail("PAIR_LABEL_LEAKAGE")
    # Candidate/empirical both generated from the identical issuance snapshot.
    if len(issuance["forecasts"])!=2:
        _fail("PAIR_CANDIDATE_ROSTER_MISMATCH")
    for w in issuance["forecasts"]:
        p=w["prediction"]
        if (p["target"]!=source["target"] or p["source_sha256"]!=issuance["source_sha256"]
                or p["code_sha256"]!=code
                or _time(p["available_at"])>origin):
            _fail("PAIR_PREDICTION_BINDING_MISMATCH")
    return origin

def _logit(p):
    # Exact native p must be finite and in-range. Clamp only the logit
    # transform boundary, not the reported native probability.
    x=min(1-1e-6,max(1e-6,_number(p)))
    return math.log(x/(1-x))

def _logistic(x):
    if x>=0:return 1/(1+math.exp(-x))
    z=math.exp(x);return z/(1+z)

def _fit_intercept(rows):
    # Minimize historical Bernoulli NLL + intercept^2/2.
    # Fixed L2=1, no candidate fitting from evaluation or query label.
    z=[(_logit(r["candidate"]),r["label"]) for r in rows]
    lo,hi=-12.0,12.0
    for _ in range(60):
        mid=(lo+hi)/2
        g=mid+sum(_logistic(a+mid)-y for a,y in z)
        if g>0:hi=mid
        else:lo=mid
    return (lo+hi)/2

def _calibrate(raw,b):
    return _number(_logistic(_logit(raw)+b))

def _sample_blocks(items,rng):
    n=len(items)
    result=[]
    while len(result)<n:
        i=rng.randrange(n)
        result.extend(items[(i+j)%n] for j in range(BLOCK))
    return result[:n]

def _interval(v):
    xs=sorted(v)
    return [xs[math.floor(.025*(len(xs)-1))],xs[math.floor(.975*(len(xs)-1))]]

def _bootstrap_loss(rows):
    rng=random.Random(SEED)
    diffs=[r["candidate_loss"]-r["baseline_loss"] for r in rows]
    return _interval([mean(_sample_blocks(diffs,rng)) for _ in range(2000)])

def _bootstrap_candidate(rows,p):
    rng=random.Random(SEED+1)
    return _interval([_calibrate(p,_fit_intercept(_sample_blocks(rows,rng))) for _ in range(400)])

RESEARCH_MODELS=("empirical","recent8_raw","shrink_recent8","seasonal_doy_45")
RESEARCH_MDE=0.01

def _season_day(value):
    # Map month/day onto a fixed leap calendar; circular distance around New Year.
    d=_time(value).date()
    return (date(2000,d.month,d.day)-date(2000,1,1)).days

CATALOG_VERSION="APE.SampledDailyModelCatalog.v1"

CATALOG_COST="deterministic CPU; no network or new quota"
CATALOG_PROVENANCE="caller verified mature historical archive, not authenticated PIT"

def catalog_definitions(history_n,season_n):
    if type(history_n) is not int or history_n<1 or type(season_n) is not int or not 0<=season_n<=history_n:
        raise ValueError("invalid common catalog sample counts")
    return [
      {"id":"empirical","version":"1","fit":"Beta(1,1) all mature labels","sample_min":1,"fit_n":history_n,"reason":"DIRECT"},
      {"id":"recent8_raw","version":"1","fit":"Beta(1,1) last <=8 mature labels","sample_min":1,"fit_n":min(8,history_n),"reason":"DIRECT"},
      {"id":"shrink_recent8","version":"1","fit":"0.25 recent + 0.75 empirical","sample_min":1,"fit_n":history_n,"reason":"DIRECT"},
      {"id":"seasonal_doy_45","version":"1","fit":"circular leap-calendar ±45 days, four empirical pseudo-observations","sample_min":6,"fit_n":season_n,"reason":"EMPIRICAL_FALLBACK" if season_n<6 else "DIRECT"}]

def model_catalog(history,origin):
    """Shared opt-in daily horizon-1 UTC model inventory; no query label.

    The day-level archive is latest-vintage with caller-provenanced availability.
    Seasonal window uses the target day (origin+1), not the sampled origin.
    """
    from .probability_candidate_v1 import validate_history
    rows,t=validate_history(history,origin)
    if not rows:raise ValueError("history unavailable")
    labels=[y for _,_,y in rows]
    base=(sum(labels)+1)/(len(labels)+2)
    recent=(sum(labels[-8:])+1)/(len(labels[-8:])+2)
    def doy(d):return (date(2000,d.month,d.day)-date(2000,1,1)).days
    day=doy(t+timedelta(days=1))
    sy=[y for o,_,y in rows if min(abs(doy(o+timedelta(days=1))-day),366-abs(doy(o+timedelta(days=1))-day))<=45]
    n=len(sy)
    season=(sum(sy)+4*base)/(n+4) if n>=6 else base
    ps=dict(zip(RESEARCH_MODELS,(base,recent,.25*recent+.75*base,season)))
    definitions=catalog_definitions(len(rows),n)
    body={"version":CATALOG_VERSION,"frequency":"SAMPLED_DAILY_EVENT","timezone":"UTC","horizon":1,
          "origin":origin,"history_sha256":fingerprint(history),"cost":CATALOG_COST,
          "provenance":CATALOG_PROVENANCE, "models":definitions,"model_probabilities":ps}
    return {**body,"catalog_sha256":fingerprint(body)}

def _research_catalog(issuance):
    source=issuance["source"]
    train=source["train"]
    if not train:_fail("PAIR_QUERY_TRAIN_MISSING")
    def day(value):
        t=_time(value)
        if (t.hour,t.minute,t.second,t.microsecond)!=(0,0,0,0):_fail("PAIR_RESEARCH_DAY_BOUNDARY")
        return t.date().isoformat()
    origin=_time(source["target"]["origin"])
    ids=set();history=[]
    for row in train:
        t=row["target"];key=t["target_id"]
        if key in ids or _time(row["available_at"])<_time(t["target_end"]) or _time(row["available_at"])>origin:
            _fail("PAIR_RESEARCH_TRAIN_INVALID")
        ids.add(key)
        history.append({"origin":day(t["origin"]),"available_at":day(row["available_at"]),"label":row["label"]})
    try:catalog=model_catalog(history,day(source["target"]["origin"]))
    except ValueError:_fail("PAIR_RESEARCH_TRAIN_INVALID")
    ps=catalog["model_probabilities"]
    if (not math.isclose(_distribution(issuance["forecasts"][0],"empirical"),ps["empirical"],abs_tol=1e-12)
            or not math.isclose(_distribution(issuance["forecasts"][1],"recent"),ps["recent8_raw"],abs_tol=1e-12)):
        _fail("PAIR_RESEARCH_NATIVE_MODEL_MISMATCH")
    return catalog

def _research_probs(issuance):
    catalog=_research_catalog(issuance)
    return dict(catalog["model_probabilities"]),catalog["models"][-1]["fit_n"]

def _research_selection(event,latest,by_id,calibration,hold,offset,binding,calibrated):
    # The first chronological mature block is the sole selection source.
    # The old calibrated recent is a comparator only: do not rank it on its fit labels.
    def enrich(rows):
        result=[]
        for r in rows:
            pp,n=_research_probs(by_id[r["target_id"]][1])
            result.append({"target_id":r["target_id"],"available_at":r["available_at"],
                           "label":r["label"],"p":pp,"season_n":n})
        return result
    choose=enrich(calibration)
    scores={m:mean((r["p"][m]-r["label"])**2 for r in choose) for m in RESEARCH_MODELS}
    preferred=min(RESEARCH_MODELS,key=lambda m:scores[m])
    selected=(preferred if scores["empirical"]-scores[preferred]>=RESEARCH_MDE else "empirical")
    reason="DEV_MDE_MET" if selected!="empirical" else "DEV_BASELINE_RETAINED"
    pp,n=_research_probs(latest)
    pp["recent8_calibrated"]=calibrated
    evaluated=enrich(hold)
    all_models=RESEARCH_MODELS+("recent8_calibrated",)
    for r in evaluated:
        r["p"]["recent8_calibrated"]=_calibrate(r["p"]["recent8_raw"],offset)
    validation={}
    for m in all_models:
        losses=[(r["p"][m]-r["label"])**2 for r in evaluated]
        baseline=[(r["p"]["empirical"]-r["label"])**2 for r in evaluated]
        yy=[r["label"] for r in evaluated]
        nll=[-math.log(min(1-1e-12,max(1e-12,r["p"][m] if r["label"] else 1-r["p"][m]))) for r in evaluated]
        validation[m]={"brier":mean(losses),"nll":mean(nll),
              "delta_baseline":mean(a-b for a,b in zip(losses,baseline)),
              "adverse":sum(a>b for a,b in zip(losses,baseline)),
              "positive_brier":mean(v for v,y in zip(losses,yy) if y) if 1 in yy else None,
              "negative_brier":mean(v for v,y in zip(losses,yy) if not y) if 0 in yy else None}
    valid={"n":len(evaluated),"positive":sum(r["label"] for r in evaluated),
           "per_model":validation,"evaluation_sha256":fingerprint(evaluated),
           "is_held_not_selection":True}
    body={"version":"APE.QuestionResearchSelection.v1","event_id":binding["event_sha256"],
          "source_sha256":binding["source_sha256"],"source_snapshot_sha256":binding["source_snapshot_sha256"],
          "as_of":binding["cutoff"],"available_at":max(r["available_at"] for r in latest["source"]["train"]),
          "availability_proxy_days":binding["data_availability_proxy_days"],"horizon":event["horizon"],
          "receipt_id":binding["receipt_id"],"checkpoint_sha256":binding["checkpoint_sha256"],
          "model_probabilities":pp,"model_catalog":_research_catalog(latest),"selected_model_id":selected,"selected_p":pp[selected],
          "reason":reason,"selection_n":len(choose),"selection_slice_sha256":fingerprint(choose),
          "selection_brier":scores,"minimum_development_gain":RESEARCH_MDE,"query_season_n":n,
          "query_season_fallback":n<6,"validation":valid,
          "limitations":"Sampled UTC target origins; seasonal day-of-year ±45 on train only, shrink fixed .25; retrospective proxy. Selection precedes held evaluation; no default promotion."}
    return {**body,"selection_sha256":fingerprint(body)}

def derive(event,baseline,report,receipt_id,*,research_selection=False):
    """Reject unbound/wrong/nonfinite predictions; deterministic pair projection.

    Caller has already used the existing native Supervisor read_receipts
    verifier; this additionally binds the exact event and checks temporal
    separation for candidate calibration. No data retrieval or write.
    """
    if research_selection and (event.get("aggregation")!="daily" or event.get("horizon")!=1 or event.get("timezone")!="UTC"):
        _fail("PAIR_RESEARCH_SAMPLED_DAILY_ONLY")
    query=_time(baseline["as_of"])
    if query.date()!=date.fromisoformat(event["origin"]):
        _fail("PAIR_QUERY_DATE_MISMATCH")
    if _time(report["reconciled_at"])!=query:
        _fail("PAIR_REPORT_CUTOFF_MISMATCH")
    issuances=report["issuances"]
    if not issuances:
        _fail("PAIR_ISSUANCE_MISSING")
    by_id={};code=code_fingerprint()
    for issuance in issuances:
        origin=_history_source(issuance,event,query,code)
        ident=issuance["source"]["target"]["target_id"]
        if ident in by_id:
            _fail("PAIR_DUPLICATE_TARGET")
        by_id[ident]=(origin,issuance)
    latest=issuances[-1]
    target=latest["source"]["target"];qid=target["target_id"]
    if _time(target["origin"])!=query:
        _fail("PAIR_QUERY_TARGET_MISSING")
    rows=[];seen=set();query_seen=False
    for pair in report["paired_rows"]:
        tid=pair["target_id"]
        if tid in seen or tid not in by_id:
            _fail("PAIR_DUPLICATE_OR_UNKNOWN_ROW")
        seen.add(tid)
        origin,i=by_id[tid];t=i["source"]["target"]
        if any(pair[k]!=t[k] for k in ("series_id","target_definition","horizon_seconds","origin","target_end")):
            _fail("PAIR_ROW_TARGET_MISMATCH")
        if (pair["representation"]!="binary" or pair["candidate_id"]!="recent"
                or pair["baseline_id"]!="empirical" or pair["metric"]!="binary_brier"):
            _fail("PAIR_ROW_MODEL_MISMATCH")
        if tid==qid:
            if pair["outcome"] is not None or pair["label_available_at"] is not None or pair["paired"] or pair["outcome_status"]!="UNKNOWN":
                _fail("PAIR_QUERY_LABEL_EXPOSED")
            query_seen=True
            continue
        if origin>=query:
            _fail("PAIR_FUTURE_ROW")
        if not pair["paired"]:
            continue
        available=_time(pair["label_available_at"])
        y=pair["outcome"]
        if (available>query or available<_time(t["target_end"])
                or type(y) is not int or y not in (0,1)):
            _fail("PAIR_CALIBRATION_LABEL_UNAVAILABLE")
        if pair["candidate_state"]!="PREDICT" or pair["baseline_state"]!="PREDICT":
            # Do not fit on apparent candidate performance from a fallback.
            continue
        b=_distribution(i["forecasts"][0],"empirical")
        c=_distribution(i["forecasts"][1],"recent")
        if (not math.isclose((b-y)**2,pair["baseline_loss"],abs_tol=1e-12)
                or not math.isclose((c-y)**2,pair["candidate_loss"],abs_tol=1e-12)):
            _fail("PAIR_SCORE_RECEIPT_MISMATCH")
        rows.append(dict(target_id=tid,origin=origin.isoformat(),available_at=available.isoformat(),
                         label=y,baseline=b,candidate=c))
    if not query_seen:
        _fail("PAIR_QUERY_ROW_MISSING")
    # Same candidate and baseline on final target, not transfer NLL.
    base=_distribution(latest["forecasts"][0],"empirical")
    raw=_distribution(latest["forecasts"][1],"recent")
    train=latest["source"]["train"]
    if len(train)==0:
        _fail("PAIR_QUERY_TRAIN_MISSING")
    direct=(sum(r["label"] for r in train)+1)/(len(train)+2)
    if (not math.isclose(base,_number(baseline["probability"]),abs_tol=1e-12)
            or not math.isclose(base,direct,abs_tol=1e-12)):
        _fail("PAIR_BASELINE_MISMATCH")
    rows.sort(key=lambda r:r["origin"])
    cut=len(rows)*3//5
    hold=rows[cut:]
    if len(hold)<12:
        _fail("PAIR_INSUFFICIENT_CALIBRATION_HOLD")
    hold_origin=_time(hold[0]["origin"])
    calibration=[r for r in rows[:cut] if _time(r["available_at"])<=hold_origin]
    n=len(calibration);positive=sum(r["label"] for r in calibration)
    if n<24 or positive<3 or n-positive<3:
        _fail("PAIR_INSUFFICIENT_CALIBRATION")
    b=_fit_intercept(calibration)
    evaluated=[]
    for r in hold:
        p=_calibrate(r["candidate"],b);y=r["label"]
        evaluated.append(dict(target_id=r["target_id"],baseline_loss=(r["baseline"]-y)**2,
                              raw_loss=(r["candidate"]-y)**2,candidate_loss=(p-y)**2))
    calibrated=_calibrate(raw,b)
    source=baseline["source"]
    binding={"kind":"same_site_binary_historical","event_sha256":fingerprint(event),
        "cutoff":query.isoformat(),"source_sha256":source["normalized"]["sha256"],
        "source_snapshot_sha256":report["snapshot_sha256"],
        "data_availability_proxy_days":source["availability_proxy_days"],
        "time_basis":"UTC retrospective latest archive; availability proxy not PIT",
        "query_target_id":qid,"query_label_used":False,"receipt_id":receipt_id,
        "checkpoint_sha256":baseline["job"]["checkpoint"]["checkpoint_sha256"],
        "run_sha256":report["run_sha256"],"code_sha256":code_fingerprint(),
        "baseline_prediction_sha256":latest["forecasts"][0]["prediction"]["prediction_sha256"],
        "candidate_prediction_sha256":latest["forecasts"][1]["prediction"]["prediction_sha256"],
        "candidate_model_sha256":latest["forecasts"][1]["prediction"]["model_sha256"]}
    body={"version":VERSION,"status":"PAIRED","p_baseline":base,"p_candidate":calibrated,
          "candidate_raw_p":raw,"reason":None,"model":"recent8_intercept_calibrated",
          "n":len(train),"calibration":{"method":"fixed L2=1 intercept on chronological matured OOS",
             "n":n,"positive":positive,"negative":n-positive,"purged":cut-n,
             "fit_end_available_at":max(r["available_at"] for r in calibration),
             "held_first_origin":hold[0]["origin"],"intercept":b,
             "calibration_sha256":fingerprint(calibration),"evaluation_sha256":fingerprint(evaluated),
             "preregistration":PREREG},
          "validation":{"n":len(hold),"baseline_brier":mean(r["baseline_loss"] for r in evaluated),
             "candidate_raw_brier":mean(r["raw_loss"] for r in evaluated),
             "candidate_brier":mean(r["candidate_loss"] for r in evaluated),
             "adverse":sum(r["candidate_loss"]>r["baseline_loss"] for r in evaluated),
             "paired_loss_difference_95_block4":_bootstrap_loss(evaluated),
             "positive_count":sum(r["label"] for r in hold),
             "label_maturity":"all hold labels available by query cutoff; hold not used in fit"},
          "uncertainty":{"candidate_calibration_only_95_block4":_bootstrap_candidate(calibration,raw),
             "warning":"Descriptive block resampling of historical calibration only, not a predictive interval or independent confirmation"},
          "memory":{"status":"NOT_CALLED","reason":"Same-site native recent protocol, separate REAL28 study",
             "decision_changed":None,"p_before":None,"p_after":None},**binding}
    if research_selection:
        body["research_selection"]=_research_selection(event,latest,by_id,calibration,hold,b,binding,calibrated)
        # Verified native TRAIN projection anchor; not independent authenticity of a supplied bundle.
        body["query_history_sha256"]=body["research_selection"]["model_catalog"]["history_sha256"]
    return {**body,"pair_sha256":fingerprint(body)}
