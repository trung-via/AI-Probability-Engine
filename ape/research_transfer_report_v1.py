"""Research-only projection of already frozen retrospective binary comparisons.

This consumer neither fits nor issues probabilities. Caller verifies source custody,
preregistration and freeze timing; hashes here bind bytes/values, not authenticity.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
import re
from statistics import mean

from .core import fingerprint
from .mathematics import binary_brier, binary_log_loss, brier_skill
from .paired_probability_v1 import _bootstrap_loss, BLOCK

VERSION = "APE.ResearchTransferReport.v1"
ARMS = ("S0", "S1", "S2", "S3", "M0", "M1", "M2", "M3")
PROVENANCE = ("task_id", "domain", "site", "source_family", "source_version",
              "source_sha256", "snapshot_sha256", "dependency_group",
              "target_definition", "horizon_value", "horizon_unit", "issue_at",
              "label_mature_at", "time_zone", "catalog_support")
STATES = ("ELIGIBLE", "ABSTAIN", "UNSUPPORTED", "NO_OP_UNSUPPORTED")
EPSILON = 1e-6
# Caller-provenanced UTC or conservative UTC-calendar proxy, not authenticated PIT.
# A proxy date must still be represented as UTC midnight, never a local timestamp
# silently recast as one-day UTC.
SUPPORTED_CATALOGS = ("ELIGIBLE", "ELIGIBLE_DATE_LEVEL_PROXY",
                      "ELIGIBLE_FIXED_PREHELD_DATE_PROXY")
TARGET_SCOPE = ("domain", "site", "source_family", "target_definition",
                "horizon_value", "horizon_unit")
CI_SCOPE = TARGET_SCOPE + ("source_version", "source_sha256", "dependency_group",
                           "time_zone", "catalog_support")


def _need(ok, reason):
    if not ok:
        raise ValueError(reason)


def _sha(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def _time(s):
    _need(type(s) is str and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})", s),
        "INVALID_TIME")
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("INVALID_TIME") from None
    return t


def _provenance(r):
    for k in PROVENANCE:
        if k == "horizon_value":
            _need(type(r[k]) is int and r[k] > 0, "INVALID_HORIZON")
        elif k in ("source_sha256", "snapshot_sha256"):
            _need(_sha(r[k]), "INVALID_SOURCE_PIN")
        else:
            _need(type(r[k]) is str and bool(r[k].strip()), "INVALID_PROVENANCE")
    _need(r["horizon_unit"] in ("minute", "hour", "day", "week"), "INVALID_HORIZON")
    _need(_time(r["issue_at"]) < _time(r["label_mature_at"]), "INVALID_MATURITY")


def _valid_p(p):
    return type(p) in (float, int) and 0 <= p <= 1 and math.isfinite(p)


def _physical_key(row):
    # A revision, another caller ID or another spelling of the same instant
    # does not create a new physical task. Source/site/target remain distinct.
    return tuple(row[k] for k in TARGET_SCOPE) + (
        _time(row["issue_at"]).astimezone(timezone.utc),)


def _native_scope(row):
    i, m = _time(row["issue_at"]), _time(row["label_mature_at"])
    return (row["time_zone"] in ("UTC", "UTC_DATE_PROXY")
            and row["catalog_support"] in SUPPORTED_CATALOGS
            and i.utcoffset() == m.utcoffset() == timedelta(0)
            and i.hour == i.minute == i.second == 0
            and m.hour == m.minute == m.second == 0)


def _predictions(rows):
    _need(type(rows) in (list, tuple) and bool(rows), "INVALID_ROSTER")
    out = {}
    physical = set()
    for row in rows:
        _need(type(row) is dict and set(row) == set(PROVENANCE) | {"arms"}, "INVALID_ROW")
        _provenance(row)
        key = row["task_id"]
        _need(key not in out, "DUPLICATE_PREDICTION")
        scope = _physical_key(row)
        _need(scope not in physical, "DUPLICATE_PHYSICAL_TASK")
        physical.add(scope)
        arms = row["arms"]
        _need(type(arms) is dict and set(arms) == set(ARMS), "INVALID_ARMS")
        for name, a in arms.items():
            _need(type(a) is dict and set(a) == {"state", "p", "reason"}, "INVALID_ARM")
            state, p, reason = a["state"], a["p"], a["reason"]
            _need(type(state) is str and state in STATES, "INVALID_STATE")
            _need(type(reason) is str and bool(reason.strip()), "INVALID_REASON")
            _need((state == "ELIGIBLE" and _valid_p(p))
                  or (state in ("ABSTAIN", "UNSUPPORTED") and p is None)
                  or (state == "NO_OP_UNSUPPORTED" and (p is None or _valid_p(p))),
                  "INVALID_PROBABILITY")
        for name, a in arms.items():
            state, p = a["state"], a["p"]
            if state == "NO_OP_UNSUPPORTED" and p is not None:
                ref = "S1" if name.startswith("S") else "M0"
                _need(name not in ("S1", "M0") and arms[ref]["state"] == "ELIGIBLE"
                      and p == arms[ref]["p"], "NOT_A_NO_OP")
        if arms["M0"]["state"] == "ELIGIBLE":
            _need(arms["S3"]["state"] == "ELIGIBLE" and arms["M0"]["p"] == arms["S3"]["p"],
                  "M0_S3_MISMATCH")
        for name in ("M1", "M2", "M3"):
            if arms[name]["state"] == "ELIGIBLE":
                _need(arms["M0"]["state"] == "ELIGIBLE", "MISSING_M0")
        # No native daily catalog efficacy for external weekly/hourly/minute tasks.
        if any(a["state"] == "ELIGIBLE" for a in arms.values()):
            _need((row["horizon_unit"], row["horizon_value"]) == ("day", 1),
                  "UNSUPPORTED_NATIVE_HORIZON")
            _need(_native_scope(row), "UNSUPPORTED_NATIVE_SCOPE")
        out[key] = row
    return out


def freeze_predictions(rows):
    """Return deterministic row-value digest before labels are admitted."""
    indexed = _predictions(rows)
    return fingerprint({"schema": VERSION, "predictions": [indexed[k] for k in sorted(indexed)]})


def _labels(labels, pred):
    _need(type(labels) in (list, tuple), "INVALID_LABEL_ROSTER")
    out = {}
    for row in labels:
        _need(type(row) is dict and set(row) == set(PROVENANCE) |
              {"label_raw_sha256", "label_state", "y"}, "INVALID_LABEL_ROW")
        _provenance(row)
        key = row["task_id"]
        _need(key not in out, "DUPLICATE_LABEL")
        _need(key in pred and all(row[k] == pred[key][k] for k in PROVENANCE),
              "LABEL_PROVENANCE_MISMATCH")
        _need(_sha(row["label_raw_sha256"]), "INVALID_LABEL_PIN")
        y, state = row["y"], row["label_state"]
        _need((state == "KNOWN" and type(y) is int and y in (0, 1))
              or (state == "UNKNOWN" and y is None), "INVALID_LABEL")
        out[key] = row
    _need(set(out) == set(pred), "LABEL_ROSTER_MISMATCH")
    return out


def _cohort(pred, labels, required):
    return [r for r in pred if labels[r["task_id"]]["label_state"] == "KNOWN"
            and all(r["arms"][a]["state"] == "ELIGIBLE" for a in required)]


def _paired(rows, labels, arm, reference, *, ci=False):
    result = {"comparable": len(rows), "cohort_sha256": fingerprint(sorted(r["task_id"] for r in rows)),
              "reference": reference, "candidate": arm, "brier_reference": None,
              "brier_candidate": None, "nll_reference": None, "nll_candidate": None,
              "bss": None, "changed": 0, "benefit": 0, "adverse": 0, "ties": 0,
              "positive_count": 0, "negative_count": 0, "observed_event_rate": None,
              "mean_p_reference": None, "mean_p_candidate": None,
              "positive_brier_reference": None, "positive_brier_candidate": None,
              "negative_brier_reference": None, "negative_brier_candidate": None,
              "brier_diff_ci95": None, "ci_reason": "EMPTY"}
    if not rows:
        return result
    p = [r["arms"][arm]["p"] for r in rows]
    q = [r["arms"][reference]["p"] for r in rows]
    y = [labels[r["task_id"]]["y"] for r in rows]
    base, cand = binary_brier(q, y), binary_brier(p, y)
    diffs = [binary_brier([a], [z])-binary_brier([b], [z]) for a,b,z in zip(p,q,y)]
    result.update(brier_reference=base, brier_candidate=cand,
                  nll_reference=binary_log_loss(q,y,epsilon=EPSILON),
                  nll_candidate=binary_log_loss(p,y,epsilon=EPSILON),
                  bss=brier_skill(cand,base) if base>0 else None,
                  changed=sum(a!=b for a,b in zip(p,q)),
                  benefit=sum(x<0 for x in diffs), adverse=sum(x>0 for x in diffs),
                  ties=sum(x==0 for x in diffs), ci_reason="NOT_REQUESTED")
    result.update(positive_count=sum(y), negative_count=len(y)-sum(y),
                  observed_event_rate=mean(y), mean_p_reference=mean(q),
                  mean_p_candidate=mean(p))
    for label, name in ((1,"positive"), (0,"negative")):
        positions = [i for i,z in enumerate(y) if z==label]
        if positions:
            result[name+"_brier_reference"] = binary_brier([q[i] for i in positions],
                                                            [label]*len(positions))
            result[name+"_brier_candidate"] = binary_brier([p[i] for i in positions],
                                                            [label]*len(positions))
    if ci:
        # Existing circular block4 study assumes one consecutive daily sequence:
        # do not concatenate sites, dependency groups, or calendar gaps.
        times = [_time(r["issue_at"]) for r in rows]
        groups = {tuple(r[k] for k in CI_SCOPE) for r in rows}
        if len(rows) >= 2*BLOCK and len(groups)==1 and all(
                b-a==timedelta(days=1) for a,b in zip(times,times[1:])):
            result["brier_diff_ci95"] = _bootstrap_loss([
                {"candidate_loss":binary_brier([a],[z]), "baseline_loss":binary_brier([b],[z])}
                for a,b,z in zip(p,q,y)])
            result["ci_reason"] = "DESCRIPTIVE_CIRCULAR_BLOCK4_SINGLE_SEQUENCE"
        else:
            result["ci_reason"] = "INSUFFICIENT_OR_MULTIPLE_GROUPS_OR_IRREGULAR"
    return result


# S arms always share a common cohort; M2/M3 share a common support cohort;
# M1 native comparison is separately eligible and must never score a no-op.
COMPARISONS = {
    "S0": ("S1", ("S0","S1","S2","S3")),
    "S2": ("S1", ("S0","S1","S2","S3")),
    "S3": ("S1", ("S0","S1","S2","S3")),
    "M1": ("M0", ("S3","M0","M1")),
    "M2": ("M0", ("S3","M0","M2","M3")),
    "M3": ("M0", ("S3","M0","M2","M3")),
}


def _domain(rows, labels):
    rows = sorted(rows,key=lambda r:(_time(r["issue_at"]),r["task_id"]))
    known=[labels[r["task_id"]]["y"] for r in rows if labels[r["task_id"]]["label_state"]=="KNOWN"]
    return {"requested":len(rows), "known":len(known), "positive_count":sum(known),
            "negative_count":len(known)-sum(known),
            "source_families":sorted({r["source_family"] for r in rows}),
            "dependency_groups":sorted({r["dependency_group"] for r in rows}),
            "coverage":{a:{s:sum(r["arms"][a]["state"]==s for r in rows) for s in STATES} for a in ARMS},
            "comparisons":{a:_paired(_cohort(rows,labels,req),labels,a,b,ci=True)
                           for a,(b,req) in COMPARISONS.items()}}


def _macro(domains):
    out={}
    for arm,(ref,_) in COMPARISONS.items():
        matched={d:v["comparisons"][arm] for d,v in domains.items() if v["comparisons"][arm]["comparable"]}
        item={"reference":ref,"candidate":arm,"domains":sorted(matched),
              "domain_count":len(matched),"comparable":sum(v["comparable"] for v in matched.values()),
              "cohorts":{d:v["cohort_sha256"] for d,v in matched.items()},
              "brier_reference":None,"brier_candidate":None,"nll_reference":None,
              "nll_candidate":None,"bss":None}
        # Equal-domain diagnostics use exactly the same common domain roster;
        # if a stratum is absent in any included domain, no stratum macro is issued.
        for k in ("brier_reference","brier_candidate","nll_reference","nll_candidate",
                  "observed_event_rate","mean_p_reference","mean_p_candidate",
                  "positive_brier_reference","positive_brier_candidate",
                  "negative_brier_reference","negative_brier_candidate"):
            item[k]=mean(v[k] for v in matched.values()) if matched and all(
                v[k] is not None for v in matched.values()) else None
        if item["brier_reference"] is not None and item["brier_reference"]>0:
            item["bss"]=brier_skill(item["brier_candidate"],item["brier_reference"])
        for k in ("changed","benefit","adverse","ties","positive_count","negative_count"):
            item[k]=sum(v[k] for v in matched.values())
        out[arm]=item
    return out


def compare_frozen(predictions, labels, *, expected_freeze_sha256):
    """All exact-ID matches or reject. UNKNOWN labels remain in coverage, never scored."""
    pred = _predictions(predictions)
    digest = freeze_predictions(predictions)
    _need(_sha(expected_freeze_sha256) and digest==expected_freeze_sha256, "FREEZE_MISMATCH")
    ys = _labels(labels,pred)
    groups=defaultdict(list)
    for r in pred.values():groups[r["domain"]].append(r)
    domains={d:_domain(rows,ys) for d,rows in sorted(groups.items())}
    result={"schema":VERSION,"scope":"RETROSPECTIVE_RESEARCH_ONLY_NO_PROMOTION",
            "warning":"Exact task IDs/provenance bind records, not source authenticity or independent science.",
            "freeze_sha256":digest,"labels_sha256":fingerprint([ys[k] for k in sorted(ys)]),
            "requested":len(pred),"known":sum(r["label_state"]=="KNOWN" for r in ys.values()),
            "positive_count":sum(r["y"]==1 for r in ys.values()),
            "negative_count":sum(r["y"]==0 for r in ys.values()),
            "epsilon":EPSILON,"domains":domains,"equal_domain_macro":_macro(domains)}
    return {**result,"report_sha256":fingerprint(result)}
