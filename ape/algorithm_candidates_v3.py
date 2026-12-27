"""Optional V3 native algorithm fits; only previously admitted labels enter."""
from collections import Counter
from datetime import timedelta
from math import exp, fsum, lgamma, log, log1p, sqrt, isfinite, comb
from statistics import NormalDist
from sys import float_info
from .core import fingerprint, timestamp
from .forecast_contract import distribution, integer, fields, number, identifier
from .model_registry import (BASELINE, CANDIDATES as V2_CANDIDATES,
                             CandidateUnavailable, fit_candidate, _empirical, _type7, mean)
from .walk_forward import _verify_source

VERSION = "APE.NativeAlgorithms.v3"
V3_CANDIDATES = ("beta_binomial", "dirichlet_multinomial", "seasonal_empirical", "seasonal_naive_quantile",
                 "exponential_smoothing", "poisson_bounded", "nb_bounded",
                 "hurdle_poisson_bounded", "gaussian_quantiles", "count_mixture")
CANDIDATES = (*V2_CANDIDATES, *V3_CANDIDATES)
MAX_ROWS = 10000


def _positive(x):
    x = number(x)
    if not 0 < x <= 1e6:
        raise ValueError("positive parameter outside supported bound")
    return x


def options(value):
    fields(value, ("period_seconds", "decay", "beta_concentration",
                   "fixed_trial_definitions", "composition_rules", "bounded_count_definitions"))
    out = dict(value)
    out["period_seconds"] = integer(value["period_seconds"], 1, 366*86400)
    out["decay"] = _positive(value["decay"])
    if out["decay"] >= 1:
        raise ValueError("decay must lie in (0,1)")
    out["beta_concentration"] = _positive(value["beta_concentration"])
    for k in ("fixed_trial_definitions", "bounded_count_definitions"):
        if type(value[k]) is not list or len(value[k]) > MAX_ROWS:
            raise ValueError("bounded definition list required")
        out[k] = [identifier(v) for v in value[k]]
        if len(set(out[k])) != len(out[k]):
            raise ValueError("duplicate definition")
    if set(out["fixed_trial_definitions"]) & set(out["bounded_count_definitions"]):
        raise ValueError("count semantics overlap")
    if type(value["composition_rules"]) is not dict or len(value["composition_rules"]) > MAX_ROWS:
        raise ValueError("bounded composition rules required")
    out["composition_rules"] = {}
    for definition, rule in value["composition_rules"].items():
        identifier(definition)
        out["composition_rules"][definition] = _composition_rule(rule)
    return out


def _composition_rule(rule):
    fields(rule, ("components", "trials", "classes"))
    components = rule["components"]
    if type(components) is not list or not 2 <= len(components) <= 8:
        raise ValueError("composition dimension outside bounds")
    components = [identifier(c) for c in components]
    if len(set(components)) != len(components):
        raise ValueError("duplicate composition components")
    n = integer(rule["trials"], 1, 128)
    classes = rule["classes"]
    if type(classes) is not dict or len(classes) != comb(n+len(components)-1,len(components)-1) or len(classes)>256:
        raise ValueError("composition must enumerate complete fixed-total support")
    rows = {}
    for label, counts in classes.items():
        identifier(label)
        if type(counts) is not list or len(counts) != len(components):
            raise ValueError("composition shape")
        counts = [integer(v, 0, n) for v in counts]
        if sum(counts) != n:
            raise ValueError("composition total")
        rows[label] = counts
    if len(set(map(tuple,rows.values()))) != len(rows):
        raise ValueError("duplicate composition vector")
    return {"components":components,"trials":n,"classes":rows}


def _normalized(log_weights):
    """Normalize log mass on declared support (never clip true labels)."""
    if any(not isfinite(v) and v != float("-inf") for v in log_weights):
        raise CandidateUnavailable("NONFINITE_LOG_MASS",1)
    finite = [v for v in log_weights if isfinite(v)]
    if not finite:
        raise CandidateUnavailable("NO_FINITE_MASS",1)
    m = max(finite)
    values = [exp(v-m) for v in log_weights]
    total = fsum(values)
    probabilities = [x/total for x in values]
    if any(x == 0 and isfinite(v) for x,v in zip(probabilities,log_weights)):
        raise CandidateUnavailable("POSITIVE_MASS_UNDERFLOW",1)
    return probabilities


def beta_binomial(n,a,b):
    n=integer(n,0,4096);a=_positive(a);b=_positive(b)
    # Recurrence from k to k+1 cancels the constant beta normalizer.
    logs=[0.]
    for k in range(n):
        logs.append(logs[-1]+log(n-k)-log(k+1)+log(a+k)-log(b+(n-k-1)))
    return _normalized(logs)


def dirichlet_multinomial(rule, order, alpha):
    rule = _composition_rule(rule)
    if (type(order) is not list or any(type(v) is not str for v in order)
            or len(order) != len(rule["classes"]) or set(order) != set(rule["classes"])):
        raise ValueError("composition class order must enumerate the complete support")
    if type(alpha) is not list or len(alpha) != len(rule["components"]):
        raise ValueError("composition alpha dimension mismatch")
    alpha = [number(a) for a in alpha]
    if any(a <= 0 for a in alpha):
        raise ValueError("composition alpha must be positive")
    # log rising factorial avoids subtracting large nearly equal lgamma
    # values, and is valid for very small positive parameters.
    return _normalized([fsum(fsum(log(a+j) for j in range(k))-lgamma(k+1)
                              for a,k in zip(alpha,rule["classes"][label]))
                        for label in order])


def _count_probs(k, mu, dispersion=None, *, positive=False):
    if mu == 0:
        if positive: raise CandidateUnavailable("NO_POSITIVE_TRAIN_LABEL",1)
        return [1.]+[0.]*k
    logs=[0.]
    for j in range(k):
        step=(log(mu)-log(j+1) if dispersion is None else
              log(j+dispersion)-log(j+1)-log1p(dispersion/mu))
        logs.append(logs[-1]+step)
    if positive: logs[0]=float("-inf")
    return _normalized(logs)


def _scale_positive_mass(probabilities, weight):
    """A positive represented mass cannot become an apparent structural zero."""
    if not 0 < weight <= 1:
        raise CandidateUnavailable("INVALID_MASS_SCALING_WEIGHT",1)
    scaled=[weight*p for p in probabilities]
    if any(p>0 and q==0 for p,q in zip(probabilities,scaled)):
        raise CandidateUnavailable("POSITIVE_MASS_UNDERFLOW",1)
    return scaled


def _equal_mixture(a,b):
    # Sum first (each value <=1) to avoid rounding both half-weight products
    # to zero even if a representable mixture exists. A zero mixture is
    # legitimate only when both component masses were exactly zero.
    p=[(x+y)*.5 for x,y in zip(a,b)]
    if any(q==0 and (x>0 or y>0) for x,y,q in zip(a,b,p)):
        raise CandidateUnavailable("POSITIVE_MASS_UNDERFLOW",1)
    return p


def _pmf(shape,p):
    k=shape["kind"]
    axis="classes" if k=="multiclass" else "max_count"
    return {"kind":k,axis:shape[axis],"probabilities":p}


def fit_v3(name, source, opt, c):
    """Fit one explicitly registered arm; V2 source guards retained."""
    if name not in (BASELINE,*CANDIDATES):
        raise ValueError("unknown runnable candidate")
    opt=options(opt)
    _verify_source(source, {}, verify_fit_catalog=False)
    t=source["target"];shape=t["spec"];k=shape["kind"];definition=t["target_definition"]
    train=source["train"]
    if len(train)>MAX_ROWS:
        raise CandidateUnavailable("TRAIN_BUDGET_EXCEEDED")
    if name in (BASELINE,*V2_CANDIDATES):
        return fit_candidate(name,t,train,source["development"],
                             train_cutoff=source["raw_boundary"]["development_start"],
                             recent_sizes=c["recent_sizes"],max_fit_attempts=c["max_fit_attempts"])
    if not train:
        raise CandidateUnavailable("NO_ADMITTED_TRAIN_LABEL")
    if c["max_fit_attempts"]<1:
        raise CandidateUnavailable("PREDECLARED_FIT_BUDGET_EXHAUSTED")
    y=[r["label"] for r in train];used=train;params={}
    if name=="beta_binomial":
        if k!="count" or definition not in opt["fixed_trial_definitions"]:
            raise CandidateUnavailable("REQUIRES_DECLARED_FIXED_TRIAL_COUNT")
        n=shape["max_count"]
        p=(sum(y)+1)/(len(y)*n+2);concentration=opt["beta_concentration"]
        a=p*concentration;b=(1-p)*concentration
        if not (isfinite(a) and isfinite(b) and a >= float_info.min and b >= float_info.min):
            raise CandidateUnavailable("BETA_CONCENTRATION_UNREPRESENTABLE",1)
        forecast=_pmf(shape,beta_binomial(n,a,b))
        params={"trials":n,"alpha":a,"beta":b,"concentration":concentration,
                "method":"smoothed pooled mean; fixed preregistered concentration"}
    elif name=="dirichlet_multinomial":
        rule=opt["composition_rules"].get(definition)
        if k!="multiclass" or rule is None or set(shape["classes"])!=set(rule["classes"]):
            raise CandidateUnavailable("REQUIRES_COMPLETE_DECLARED_COMPOSITION_SUPPORT")
        alpha=[1+sum(rule["classes"][v][j] for v in y) for j in range(len(rule["components"]))]
        forecast=_pmf(shape,dirichlet_multinomial(rule,shape["classes"],alpha))
        params={"rule":rule,"posterior_alpha":alpha,"method":"Dirichlet(1) posterior predictive joint composition"}
    elif name=="seasonal_empirical":
        pre=timestamp(t["origin"]);period=opt["period_seconds"]
        used=[r for r in train if (pre-timestamp(r["target"]["origin"]))%timedelta(seconds=period)==timedelta(0)]
        if not used: raise CandidateUnavailable("NO_ADMITTED_SEASONAL_PHASE_MATCH")
        forecast=_empirical(shape,[r["label"] for r in used])
        params={"period_seconds":period,"method":"exact UTC phase-matched empirical; no nearest-row substitution"}
    elif name=="seasonal_naive_quantile":
        if k!="quantile":raise CandidateUnavailable("UNSUPPORTED_TARGET_KIND")
        lag=timedelta(seconds=opt["period_seconds"])
        by_time={timestamp(r["target"]["origin"]):r for r in train}
        anchor=by_time.get(timestamp(t["origin"])-lag)
        if anchor is None:raise CandidateUnavailable("NO_ADMITTED_EXACT_SEASONAL_LAG")
        errors=[];ids={anchor["target"]["target_id"]}
        for when,row in by_time.items():
            prior=by_time.get(when-lag)
            if prior is not None:
                errors.append(row["label"]-prior["label"])
                ids.update((row["target"]["target_id"],prior["target"]["target_id"]))
        if not errors:raise CandidateUnavailable("NO_ADMITTED_SEASONAL_RESIDUAL_PAIR")
        used=[r for r in train if r["target"]["target_id"] in ids]
        forecast={"kind":k,"levels":shape["levels"],
                  "values":[anchor["label"]+v for v in _type7(errors,shape["levels"])]}
        params={"period_seconds":opt["period_seconds"],"anchor_id":anchor["target"]["target_id"],
                "residual_pairs":len(errors),"method":"exact seasonal naive location plus empirical lag residual quantiles"}
    elif name=="exponential_smoothing":
        if k not in ("binary","multiclass","count"):raise CandidateUnavailable("UNSUPPORTED_TARGET_KIND")
        decay=opt["decay"]; pre=timestamp(t["origin"]); period=opt["period_seconds"]
        weights=[exp(log(decay)*((pre-timestamp(r["target"]["origin"])).total_seconds()/period)) for r in train]
        if not any(weights):raise CandidateUnavailable("ALL_HISTORY_WEIGHTS_UNDERFLOW",1)
        if k=="binary":
            forecast={"kind":k,"p":(1+fsum(w*v for w,v in zip(weights,y)))/(2+fsum(weights))}
        else:
            support=shape["classes"] if k=="multiclass" else range(shape["max_count"]+1)
            weighted=Counter()
            for w,v in zip(weights,y):weighted[v]+=w
            forecast=_pmf(shape,[(1+weighted[v])/(len(support)+fsum(weights)) for v in support])
        params={"decay":decay,"period_seconds":period,"method":"calendar-time exponential weights plus unit pseudocount"}
    elif name=="gaussian_quantiles":
        if k!="quantile":raise CandidateUnavailable("UNSUPPORTED_TARGET_KIND")
        if len(y)<2:raise CandidateUnavailable("INSUFFICIENT_VARIANCE_SAMPLE")
        mu=mean(y)
        # Scale before squaring to avoid false zero or overflow of variance.
        deviations=[v-mu for v in y]
        scale=max(abs(v) for v in deviations)
        if not isfinite(scale):
            raise CandidateUnavailable("GAUSSIAN_SCALE_UNREPRESENTABLE",1)
        sigma=(scale*sqrt(fsum((v/scale)**2 for v in deviations)/(len(y)-1))
               if scale else 0.)
        if not isfinite(sigma) or (scale>0 and sigma==0):
            raise CandidateUnavailable("GAUSSIAN_SCALE_UNREPRESENTABLE",1)
        forecast={"kind":k,"levels":shape["levels"],"values":[mu+sigma*NormalDist().inv_cdf(q) for q in shape["levels"]]}
        params={"mean":mu,"sample_sd":sigma,"method":"Gaussian plug-in quantiles; no parameter confidence claim"}
    else:
        if k!="count" or definition not in opt["bounded_count_definitions"]:
            raise CandidateUnavailable("REQUIRES_DECLARED_BOUNDED_COUNT_DOMAIN")
        n=shape["max_count"];mu=mean(y);params={"domain":"conditional on 0 <= count <= K","K":n,"plug_in_mean":mu}
        if name=="nb_bounded":
            if len(y)<2:raise CandidateUnavailable("INSUFFICIENT_DISPERSION_SAMPLE")
            var=fsum((v-mu)**2 for v in y)/(len(y)-1)
            if var<=mu or mu<=0:raise CandidateUnavailable("NO_POSITIVE_NB_OVERDISPERSION",1)
            dispersion=mu*mu/(var-mu)
            if not isfinite(dispersion) or dispersion < float_info.min:
                raise CandidateUnavailable("NB_DISPERSION_UNREPRESENTABLE",1)
            p=_count_probs(n,mu,dispersion)
            params.update({"sample_variance":var,"size":dispersion,"method":"moment plug-in, conditional NB PMF"})
        elif name=="hurdle_poisson_bounded":
            pos=[v for v in y if v>0]
            if not pos or n==0:raise CandidateUnavailable("NO_POSITIVE_TRAIN_LABEL",1)
            p0=(len(y)-len(pos)+1)/(len(y)+2)
            p=[p0]+_scale_positive_mass(_count_probs(n,mean(pos),positive=True)[1:],1-p0)
            params.update({"zero_probability":p0,"positive_mean":mean(pos),"method":"smoothed zero hurdle; positive conditional Poisson plug-in"})
        else:
            p=_count_probs(n,mu)
            params["method"]="moment plug-in, conditional Poisson PMF"
            if name=="count_mixture":
                q=_empirical(shape,y)["probabilities"]
                p=_equal_mixture(p,q)
                params.update({"empirical_weight":.5,"method":"fixed mixture of bounded Poisson and smoothed empirical"})
        forecast=_pmf(shape,p)
    if k=="quantile" and any(not isfinite(v) for v in forecast["values"]):
        raise CandidateUnavailable("NONFINITE_PREDICTIVE_QUANTILE",1)
    forecast=distribution(shape,forecast)
    model={"candidate_id":name,"version":VERSION,"train_ids":[r["target"]["target_id"] for r in used],
           "development_ids":[],"parameters":params,"fit_attempt_count":1,"shape":shape,
           "training_sha256":fingerprint(used),"development_sha256":fingerprint([]),
           "distribution_sha256":fingerprint(forecast)}
    return {"model":model,"model_sha256":fingerprint(model),"distribution":forecast}
