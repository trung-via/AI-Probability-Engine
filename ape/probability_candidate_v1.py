"""Bounded retrospective binary candidate; never used by default.

All inputs are explicit ISO date-level labels. Availability is caller-provenanced;
a date proxy is not authenticated PIT. No query label, external calls or side effects.
"""
from datetime import date
from math import exp,log,isfinite
from statistics import mean,pvariance

MODELS=("empirical","recent8","seasonal_month")
def _day(s):
    if type(s) is not str:raise ValueError("ISO date string required")
    d=date.fromisoformat(s)
    if d.isoformat()!=s:raise ValueError("canonical ISO date required")
    return d

def validate_history(history,origin):
    cutoff=_day(origin)
    if type(history) not in (list,tuple):raise ValueError("history list required")
    rows=[];last=None
    for row in history:
        if type(row) is not dict or set(row)!={"origin","available_at","label"}:
            raise ValueError("invalid historical row")
        o,a=_day(row["origin"]),_day(row["available_at"])
        y=row["label"]
        if type(y) is not int or y not in (0,1) or o>=cutoff or a<=o or a>cutoff or (last is not None and o<=last):
            raise ValueError("invalid chronology, label or cutoff")
        last=o;rows.append((o,a,y))
    return rows,cutoff

def _beta(labels):
    return (1+sum(labels))/(2+len(labels))

def _models(rows,t):
    prior=[y for o,a,y in rows if o<t and a<=t]
    same=[y for o,a,y in rows if o<t and a<=t and o.month==t.month]
    return {"empirical":_beta(prior),"recent8":_beta(prior[-8:]),"seasonal_month":_beta(same) if same else _beta(prior)}

def diagnostics(history,origin):
    rows,t=validate_history(history,origin)
    labs=[y for _,_,y in rows]
    season=[mean([y for o,_,y in rows if o.month==m]) for m in range(1,13) if any(o.month==m for o,_,_ in rows)]
    return {"n":len(labs),"positive":sum(labs),"prevalence":mean(labs) if labs else None,
            "bernoulli_variance":pvariance(labs) if labs else None,
            "seasonal_gap":max(season)-min(season) if len(season)>1 else None,
            "season_months":len(season),
            "rate_shift":mean(labs[-12:])-mean(labs[-48:-12]) if len(labs)>=48 else None}

def routed_model(diag):
    if diag["n"]<24 or diag["prevalence"]<.1 or diag["prevalence"]>.9:return "empirical"
    if diag["rate_shift"] is not None and abs(diag["rate_shift"])>.15:return "recent8"
    if diag["season_months"]==12 and diag["seasonal_gap"] is not None and diag["seasonal_gap"]>.30:return "seasonal_month"
    return "empirical"

def model_probabilities(history,origin):
    rows,t=validate_history(history,origin)
    if not rows:raise ValueError("history unavailable")
    return _models(rows,t)

def _sigmoid(x):
    return 1/(1+exp(-max(-35,min(35,x))))
def calibrate(p,offset):
    if not 0<p<1 or not isfinite(offset):raise ValueError("invalid probability")
    return _sigmoid(log(p/(1-p))+offset)
def fit_intercept(pairs):
    # Fixed 1-ridge logit intercept, no slope fit; pairs are pre-cutoff OOS.
    if not pairs or any(not 0<p<1 or type(y) is not int or y not in (0,1) for p,y in pairs):
        raise ValueError("invalid calibration pairs")
    b=0.
    for _ in range(30):
        ps=[calibrate(p,b) for p,_ in pairs]
        b-=(sum(pp-y for pp,(_,y) in zip(ps,pairs))+b)/(1+sum(pp*(1-pp) for pp in ps))
    return b

def candidate_probability(history,origin):
    """Selection on earlier OOS, intercept-calibration on a disjoint later block."""
    rows,t=validate_history(history,origin)
    out={"p":None,"model":None,"reason":"INSUFFICIENT_HISTORY","n":len(rows)}
    if len(rows)<40 or min(sum(y for _,_,y in rows),sum(1-y for _,_,y in rows))<3:return out
    # OOS predictions require >=20 mature predecessors; labels not used for their predictions.
    oos=[]
    for d,a,y in rows:
        if sum(o<d and v<=d for o,v,_ in rows)>=20:oos.append((d,a,y,_models(rows,d)))
    mid=len(oos)//2
    if mid<8 or len(oos)-mid<8:return out
    cal=oos[mid:];dev=[r for r in oos[:mid] if r[1]<=cal[0][0]]
    if len(dev)<8:return out
    scores={m:mean((ps[m]-y)**2 for _,_,y,ps in dev) for m in MODELS}
    selected=min(MODELS,key=lambda m:scores[m])
    off=fit_intercept([(ps[selected],y) for _,_,y,ps in cal])
    raw=_models(rows,t)[selected]
    return {"p":calibrate(raw,off),"raw_p":raw,"model":selected,"reason":None,"n":len(rows),
            "dev_n":len(dev),"cal_n":len(cal),"dev_brier":scores,"logit_intercept":off,
            "dev_last_availability":max(a for _,a,_,_ in dev).isoformat(),
            "cal_first_origin":cal[0][0].isoformat(),"cutoff":origin,
            "uncertainty":None,"uncertainty_reason":"No validated interval for calibrated candidate"}

def fixed_weights(losses,eta=8.):
    if set(losses)!=set(MODELS) or not isfinite(eta) or eta<=0 or any(not 0<=x<=1 for x in losses.values()):
        raise ValueError("invalid losses")
    a={m:exp(-eta*losses[m]) for m in MODELS};z=sum(a.values())
    return {m:a[m]/z for m in MODELS}
def dynamic_weights(weights,available_errors,eta=2.):
    """Hedge update with caller-supplied already-mature losses. No direct label access."""
    if set(weights)!=set(MODELS) or any(not isfinite(w) or w<=0 for w in weights.values()) or abs(sum(weights.values())-1)>1e-9:
        raise ValueError("invalid weights")
    if not isfinite(eta) or eta<=0:raise ValueError("invalid eta")
    if any(set(row)!=set(MODELS) or any(not 0<=l<=1 for l in row.values()) for row in available_errors):
        raise ValueError("invalid available errors")
    if not available_errors:return dict(weights)
    vals={m:log(weights[m])-eta*sum(r[m] for r in available_errors) for m in MODELS};mx=max(vals.values())
    a={m:exp(v-mx) for m,v in vals.items()};z=sum(a.values())
    return {m:a[m]/z for m in MODELS}


