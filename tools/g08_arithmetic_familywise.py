"""Opt-in research-only admission for the fixed G08 numeric formula catalog."""

import math

from ape.core import fingerprint
from tools import g08_arithmetic_search as v1

VERSION = "ape-arithmetic-search-familywise-exploratory-v1"
FAMILY_SIZE = 10
ALPHA = 0.05
MIN_RESEARCH_R2 = 0.05


def _betacf(a,b,x):
    # Modified Lentz for the Euler incomplete-beta continued fraction.
    def guard(z):
        return math.copysign(max(abs(z),1e-300),z)
    ab=a+b
    c=1.
    d=1/guard(1-ab*x/(a+1))
    h=d
    for m in range(1,257):
        den=a+2*m
        for factor in (m*(b-m)*x/((den-1)*den),
                       -(a+m)*(ab+m)*x/(den*(den+1))):
            c=guard(1+factor/c)
            d=1/guard(1+factor*d)
            step=c*d
            h*=step
        if abs(step-1)<3e-14:
            return h
    raise ValueError("beta continued fraction did not converge")

def _ibeta(x,a,b):
    if x == 0:
        return 0.
    if x == 1:
        return 1.
    factor=math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log1p(-x))
    if x<(a+1)/(a+b+2):
        p=factor*_betacf(a,b,x)/a
    else:
        p=1-factor*_betacf(b,a,1-x)/b
    if not -1e-13<=p<=1+1e-13:
        raise ValueError("invalid beta probability")
    return min(1.,max(0.,p))

def slope_p(r2, n):
    """Two-sided OLS slope tail under the stipulated complete Gaussian null."""
    if type(n) is not int or not 3 <= n <= v1.MAX_ROWS:
        raise ValueError("invalid research row count")
    if type(r2) not in (int, float) or not math.isfinite(r2) or not -1e-14 <= r2 <= 1+1e-14:
        raise ValueError("invalid fitted R2")
    return _ibeta(1-min(1.,max(0.,r2)),(n-2)/2,.5)



def _holm(ps):
    """All catalog slots participate; stop at the first failed comparison."""
    if len(ps) != FAMILY_SIZE or not all(0 <= p <= 1 for p in ps):
        raise ValueError("invalid fixed candidate family")
    admitted = []
    for rank, index in enumerate(sorted(range(FAMILY_SIZE), key=lambda j: (ps[j], j))):
        if ps[index] > ALPHA / (FAMILY_SIZE - rank):
            break
        admitted.append(index)
    return admitted


def discover(research_rows, held_rows):
    """Select under the optional complete-Gaussian-null protocol, then score once."""
    research = v1._rows(research_rows)
    n = len(research)
    if n < 3:
        raise ValueError("at least three research rows required")
    held_input = v1._rows(held_rows)
    catalog = v1._catalog()
    if len(catalog) != FAMILY_SIZE:
        raise ValueError("unexpected G08 catalog size")
    baseline, _, attempts, status = v1._fit_search(research)
    if status == "NO_RESEARCH_VARIATION":
        attempts.extend({"kind": "candidate", "catalog_index": i, "basis": basis,
                         "status": "NOT_FIT", "reason": status}
                        for i, basis in enumerate(catalog))
    family = attempts[1:]
    base_mse = attempts[0]["research_mse"]
    for i, trial in enumerate(family):
        if trial["catalog_index"] != i or trial["basis"] != catalog[i]:
            raise ValueError("unexpected G08 catalog order")
        r2 = 1 - trial["research_mse"] / base_mse if trial["status"] == "SCORED" else None
        trial.update(research_r2=r2, research_p=slope_p(max(0, r2), n) if r2 is not None else 1.)
    admitted = set(_holm([trial["research_p"] for trial in family]))
    for i, trial in enumerate(family):
        trial["holm_rejected"] = i in admitted
        trial["eligible"] = (i in admitted and trial["research_r2"] is not None
                             and trial["research_r2"] >= MIN_RESEARCH_R2)
    chosen = min((trial for trial in family if trial["eligible"]),
                 key=lambda t: (t["research_selection_score"], t["catalog_index"]), default=None)
    frozen = {"profile": VERSION, "baseline": attempts[0]["candidate_sha256"],
              "selected": chosen["candidate_sha256"] if chosen else None}
    frozen_sha256 = fingerprint(frozen)
    held = v1._evaluate_held(baseline, chosen, held_input)
    return {
        "evidence_type": "CALLER_SUPPLIED_PROVENANCE_UNVERIFIED_EXPLORATORY_ONLY",
        "g08": "WAIT", "scientific_acceptance_evaluated": False,
        "config": {"version": VERSION, "family_size": FAMILY_SIZE, "alpha": ALPHA,
                   "min_observed_research_r2": MIN_RESEARCH_R2, "complexity_penalty": v1.PENALTY,
                   "metric": v1.CONFIG["metric"], "actual_partition_rows": [n, held["rows"]],
                   "p_model": "CONDITIONAL_COMPLETE_IID_GAUSSIAN_NULL"},
        "research_status": ("SELECTED_ON_RESEARCH" if chosen else
                            status if status == "NO_RESEARCH_VARIATION" else "NO_RESEARCH_SELECTION"),
        "attempts": attempts,
        "counts": {key.lower(): sum(t["status"] == key for t in attempts)
                   for key in ("SCORED", "REJECTED", "DUPLICATE", "NOT_FIT")},
        "frozen_candidate": frozen, "frozen_sha256": frozen_sha256, "held": held,
    }
