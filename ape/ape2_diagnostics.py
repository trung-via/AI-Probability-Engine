"""APE 2 research diagnostics: CORP / Triptych principles, not recalibration.

Tie-weighted exact-integer adjacent pool comparisons. The in-sample monotone
fit is used only to decompose the score, and is never emitted as test p.
NO_ALERT is a discrete decision, not a numeric threshold outside [0,1].
"""
from collections import defaultdict
from math import fsum

from .mathematics import binary_brier, binary_log_loss


def _validate(probs, labels):
    # Validate via the frozen scorer, then constrain supported row-level inputs.
    if type(probs) not in (list, tuple) or type(labels) not in (list, tuple) or not len(probs) or len(probs)!=len(labels):
        raise ValueError("nonempty paired forecasts required")
    for p, y in zip(probs,labels):
        if type(p) not in (float,int) or not 0<=p<=1 or type(y) is not int or y not in (0,1):
            raise ValueError("finite binary sample required")


def corp_brier(probs, labels, *, epsilon):
    """Descriptive CORP decomposition with tied p kept intact.

    Brier = MCB - DSC + UNC: MCB is raw minus monotone fit, DSC uncertainty
    minus monotone fit, UNC prevalence times complement. Diagnostics only:
    no model or calibrated probabilities for individual test observations.
    """
    _validate(probs, labels)
    buckets = defaultdict(lambda:[0,0])
    for p,y in zip(probs,labels):
        buckets[p][0]+=1
        buckets[p][1]+=y
    pools=[]
    for p,(n,h) in sorted(buckets.items()):
        pools.append([p,p,n,h,p*n])
        while len(pools)>1 and pools[-2][3]*pools[-1][2] > pools[-1][3]*pools[-2][2]:
            a,b=pools[-2:]
            pools[-2:]=[[a[0],b[1],a[2]+b[2],a[3]+b[3],a[4]+b[4]]]
    # Equal-rate adjacent plateaus are collapsed for a reproducible curve.
    merged=[]
    for p in pools:
        if merged and merged[-1][3]*p[2]==p[3]*merged[-1][2]:
            a=merged.pop()
            p=[a[0],p[1],a[2]+p[2],a[3]+p[3],a[4]+p[4]]
        merged.append(p)
    n=len(labels)
    k=sum(labels)
    # Pool SSE = h(1-rate)^2 + (n-h)rate^2 = h(n-h)/n.
    fitted=fsum(h*(m-h)/m for _,_,m,h,_ in merged)/n
    uncertainty=k*(n-k)/n**2
    raw=binary_brier(probs,labels)
    mis=raw-fitted
    dis=uncertainty-fitted
    tol=1e-12
    if mis < -tol or dis < -tol:
        raise ArithmeticError("monotone fit inconsistent")
    # Guard harmless rounding without concealing a real counterexample.
    mis=max(0.0,mis);dis=max(0.0,dis)
    error=raw-(mis-dis+uncertainty)
    if abs(error)>tol:
        raise ArithmeticError("Brier decomposition residual")
    return {"n":n, "positive":k, "negative":n-k, "raw_brier":raw,
            "nll":binary_log_loss(probs,labels,epsilon=epsilon), "monotone_fit_brier":fitted,
            "miscalibration":mis, "discrimination":dis, "uncertainty":uncertainty,
            "identity_residual":error,
            "reliability_plateaus":[{"min_p":lo,"max_p":hi,"count":m,"events":h,
                                     "mean_p":sp/m,"observed_rate":h/m} for lo,hi,m,h,sp in merged],
            "use":"IN_SAMPLE_DIAGNOSTIC_ONLY_NOT_RECALIBRATION"}


def threshold_decision(probs, labels, *, policy, threshold=None):
    """A threshold fixed elsewhere or an explicit no-alert choice."""
    _validate(probs,labels)
    if policy=="NO_ALERT":
        if threshold is not None:
            raise ValueError("NO_ALERT takes no threshold")
        alert=[False]*len(probs)
    elif policy=="THRESHOLD":
        if type(threshold) not in (int,float) or not 0<=threshold<=1:
            raise ValueError("threshold outside [0,1]")
        alert=[p>=threshold for p in probs]
    else:
        raise ValueError("unknown decision policy")
    tp=sum(a and y==1 for a,y in zip(alert,labels))
    fp=sum(a and y==0 for a,y in zip(alert,labels))
    pos=sum(labels);neg=len(labels)-pos
    return {"policy":policy,"threshold":threshold,"n":len(labels),
            "positive":pos,"negative":neg,"TP":tp,"FN":pos-tp,"FP":fp,"TN":neg-fp,
            "alerts":tp+fp,"false_alert_rate":fp/neg if neg else None,
            "miss_rate":(pos-tp)/pos if pos else None}


def triptych(probs, labels, *, thresholds, epsilon):
    """Reliability + ROC + Murphy elementary-score curve.

    Murphy score is 2*(theta*FP+(1-theta)*FN)/n; it is a proper-score
    elementary component and its exact integral over 0..1 equals Brier.
    The reported integral evaluates each piecewise linear segment at its
    midpoint, not a coarse chart grid. Ties alert (p>=theta). ROC and Murphy
    on test are descriptive only; never select an operating threshold here.
    """
    _validate(probs,labels)
    if (type(thresholds) not in (list,tuple) or len(thresholds)>100
            or not thresholds or any(type(t) not in (int,float) or not 0<=t<=1 for t in thresholds)
            or list(thresholds)!=sorted(set(thresholds))):
        raise ValueError("thresholds must be ordered unique finite probabilities")
    n=len(labels)
    # Prefix counts by predicted probability yield the exact piecewise
    # integral in O(n log n), with a possible mass at 0 / 1 handled explicitly.
    counts=defaultdict(lambda:[0,0])
    for p,y in zip(probs,labels):
        counts[p][y]+=1
    negatives=n-sum(labels)
    fp,fn=negatives,0
    left=0.0
    components=[]
    for p,(z,o) in sorted(counts.items()):
        if p>left:
            mid=left+(p-left)/2
            components.append((p-left)*2*(mid*fp+(1-mid)*fn)/n)
        fp-=z;fn+=o;left=p
    if left<1:
        mid=left+(1-left)/2
        components.append((1-left)*2*(mid*fp+(1-mid)*fn)/n)
    integral=fsum(components)
    corp=corp_brier(probs,labels,epsilon=epsilon)
    if abs(integral-corp["raw_brier"])>1e-12:
        raise ArithmeticError("Murphy integral differs from Brier")
    # AUC counts ordered positive-negative pairs with half credit for ties.
    below=0;twice_correct=0
    for _,(z,o) in sorted(counts.items()):
        twice_correct+=o*(2*below+z)
        below+=z
    auc=twice_correct/(2*corp["positive"]*corp["negative"]) if corp["positive"] and corp["negative"] else None
    curve=[]
    for theta in thresholds:
        d=threshold_decision(probs,labels,policy="THRESHOLD",threshold=theta)
        curve.append({**d,"true_positive_rate":d["TP"]/d["positive"] if d["positive"] else None,
                      "murphy_score":2*(theta*d["FP"]+(1-theta)*d["FN"])/n})
    return {"corp":corp,"roc_auc":auc,"threshold_curve":curve,"murphy_integral":integral,
            "murphy_integral_residual":integral-corp["raw_brier"],
            "no_alert":threshold_decision(probs,labels,policy="NO_ALERT"),
            "use":"DESCRIPTIVE_ONLY_NO_THRESHOLD_SELECTION"}
