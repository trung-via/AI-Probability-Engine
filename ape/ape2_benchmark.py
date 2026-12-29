"""Research-only binary benchmark: a forecast manifest is never live issuance.

The caller freezes predictions, then separately supplies released labels. SHA
binding detects mutation relative to a trusted caller digest, not timestamps,
source rights, hidden custody or independent chronological proof.
"""
from datetime import date, datetime, timedelta
import re

from .core import canonical_json, fingerprint, parse_json
from .versioned_evidence import canonical_time as _utc
from .mathematics import binary_brier, binary_log_loss, paired_block_bootstrap


VERSION = "APE.ResearchBinaryBenchmark.v1"
MAX_ROWS = 5000
TASK_KEYS = set("task_id event_definition scope horizon_seconds label_policy label_version_policy arms baseline split_start split_end holdout_groups known_ahead_features block_length replicates seed epsilon".split())
ROW_KEYS = set("event_id entity source_group origin cutoff target_end source_sha source_status features p".split())
FEATURE_KEYS = set("name event_time available_at source_sha".split())
LABEL_KEYS = set("event_id y available_at version_sha".split())


def _require(test, msg):
    if not test:
        raise ValueError(msg)


def _keys(value, keys):
    _require(type(value) is dict and set(value) == keys, "invalid field set")


def _name(x):
    _require(type(x) is str and bool(x.strip()) and len(x) <= 512, "invalid text")
    return x


def _digest(x):
    _require(type(x) is str and bool(re.fullmatch(r"[0-9a-f]{64}", x)), "invalid SHA256")
    return x


def _int(x, lo, hi):
    _require(type(x) is int and lo <= x <= hi, "integer outside supported range")
    return x


def _prob(x):
    _require(x is None or (type(x) in (float, int) and 0 <= x <= 1), "invalid probability")
    return x


def _names(x, *, nonempty=False):
    _require(type(x) is list and (not nonempty or bool(x)) and len(x) <= 100, "invalid list")
    for a in x:
        _name(a)
    _require(len(set(x)) == len(x), "duplicate list member")
    return list(x)


def task_spec(task):
    _keys(task, TASK_KEYS)
    t = dict(task)
    for k in ("task_id", "event_definition", "label_policy"):
        _name(t[k])
    _require(t["scope"] in ("SYNTHETIC_FIXTURE", "PUBLIC_HISTORICAL"), "research scope only")
    _require(t["label_version_policy"] == "FIRST_OBSERVED", "revised labels need separate analysis")
    _int(t["horizon_seconds"], 1, 366 * 86400)
    t["arms"] = _names(t["arms"], nonempty=True)
    _require(2 <= len(t["arms"]) <= 20 and t["baseline"] in t["arms"], "invalid locked comparators")
    t["holdout_groups"] = _names(t["holdout_groups"], nonempty=True)
    t["known_ahead_features"] = _names(t["known_ahead_features"])
    for k in ("split_start", "split_end"):
        t[k] = _utc(t[k])
    _require(t["split_start"] < t["split_end"], "invalid held split")
    _int(t["block_length"], 1, MAX_ROWS // 2)
    _int(t["replicates"], 2, 10000)
    _int(t["seed"], 0, 2**64 - 1)
    # Reuse the unchanged scorer's exact epsilon validation.
    binary_log_loss([.5], [0], epsilon=t["epsilon"])
    return t


def rolling_origin_windows(metadata, cutoffs, *, heldout_groups, horizon_seconds):
    """Materialize exact train/test IDs; no labels or values admitted here.

    A training row must be mature strictly before the cutoff and outside ALL
    heldout source groups; a test row begins at the declared cutoff, is from a
    heldout source group, and has the declared target duration. Unknown label
    maturity means unavailable for training rather than imputed.
    """
    _int(horizon_seconds, 1, 366 * 86400)
    heldout = set(_names(heldout_groups, nonempty=True))
    _require(type(metadata) is list and 1 <= len(metadata) <= MAX_ROWS, "bounded metadata")
    _require(type(cutoffs) is list and 1 <= len(cutoffs) <= MAX_ROWS, "bounded cutoffs")
    co = [_utc(c) for c in cutoffs]
    _require(co == sorted(set(co)), "cutoffs must be increasing and unique")
    keys = {"event_id", "source_group", "origin", "target_end", "label_available_at"}
    rows = []
    seen = set()
    for raw in metadata:
        _keys(raw, keys)
        eid, group = _name(raw["event_id"]), _name(raw["source_group"])
        _require(eid not in seen, "duplicate metadata ID")
        seen.add(eid)
        origin, end = _utc(raw["origin"]), _utc(raw["target_end"])
        _require(datetime.fromisoformat(end.replace("Z", "+00:00")) -
                 datetime.fromisoformat(origin.replace("Z", "+00:00")) ==
                 timedelta(seconds=horizon_seconds), "horizon mismatch")
        available = None if raw["label_available_at"] is None else _utc(raw["label_available_at"])
        _require(available is None or available >= end, "label predates target end")
        rows.append((origin, eid, group, end, available))
    rows.sort()
    return [{"cutoff": c,
             "train_ids": [eid for o, eid, g, e, a in rows if g not in heldout and
                           o < c and a is not None and a < c],
             "test_ids": [eid for o, eid, g, e, a in rows if g in heldout and o == c]}
            for c in co]


def _row(raw, t):
    _keys(raw, ROW_KEYS)
    r = dict(raw)
    for k in ("event_id", "entity", "source_group"):
        _name(r[k])
    _require(r["source_group"] in t["holdout_groups"], "held source group required")
    for k in ("origin", "cutoff", "target_end"):
        r[k] = _utc(r[k])
    _require(t["split_start"] <= r["origin"] < t["split_end"] and r["cutoff"] <= r["origin"],
             "invalid origin/cutoff/split")
    _require(datetime.fromisoformat(r["target_end"].replace("Z", "+00:00")) -
             datetime.fromisoformat(r["origin"].replace("Z", "+00:00")) ==
             timedelta(seconds=t["horizon_seconds"]), "horizon mismatch")
    _digest(r["source_sha"])
    _require(r["source_status"] in ("VERIFIED", "PROXY", "UNKNOWN", "SYNTHETIC"), "invalid source status")
    _require((r["source_status"] == "SYNTHETIC") == (t["scope"] == "SYNTHETIC_FIXTURE"),
             "scope/status mismatch")
    _require(type(r["features"]) is list and len(r["features"]) <= 100, "invalid features")
    features = []
    seen = set()
    for f in r["features"]:
        _keys(f, FEATURE_KEYS)
        x = dict(f)
        name = _name(x["name"])
        _require(name not in seen, "duplicate feature")
        seen.add(name)
        for k in ("event_time", "available_at"):
            x[k] = _utc(x[k])
        _digest(x["source_sha"])
        known_ahead = name in t["known_ahead_features"]
        # Match the version store's conservative as-of boundary. Equal-time
        # observations or publications cannot establish ordering at cutoff.
        # Only declared synthetic known-ahead fixtures can assert their
        # simulated calendar availability at the same instant. Their old
        # immutable manifests remain readable; this is not PIT evidence.
        synthetic_equal = t["scope"] == "SYNTHETIC_FIXTURE" and known_ahead
        _require(x["available_at"] < r["cutoff"] or
                 (synthetic_equal and x["available_at"] == r["cutoff"]),
                 "feature availability must precede cutoff")
        _require(known_ahead or x["event_time"] < r["cutoff"],
                 "ordinary feature event must precede cutoff")
        _require(known_ahead or x["event_time"] <= x["available_at"],
                 "ordinary feature available before event")
        features.append(x)
    r["features"] = sorted(features, key=lambda f: f["name"])
    _keys(r["p"], set(t["arms"]))
    r["p"] = {k: _prob(v) for k, v in r["p"].items()}
    return r


def freeze_predictions(task, rows, *, frozen_at):
    """Construct canonical immutable-by-content manifest, excluding all labels."""
    t = task_spec(task)
    frozen_at = _utc(frozen_at)
    _require(type(rows) is list and 1 <= len(rows) <= MAX_ROWS, "bounded predictions")
    rs = [_row(r, t) for r in rows]
    _require(len({r["event_id"] for r in rs}) == len(rs), "duplicate event ID")
    logical = {(r["source_group"], r["entity"], r["origin"], r["target_end"]) for r in rs}
    _require(len(logical) == len(rs), "duplicate logical event")
    _require(all(r["origin"] <= frozen_at for r in rs), "manifest precedes prediction origin")
    body = {"version": VERSION, "task": t, "rows": sorted(rs, key=lambda r: (r["origin"], r["event_id"])),
            "frozen_at": frozen_at, "provenance": "CALLER_DECLARED_NOT_INDEPENDENT_TIME_ATTESTATION",
            "formal_gate_advanced": False}
    return {**parse_json(canonical_json(body)), "prediction_sha256": fingerprint(body)}


def _verify(manifest, expected):
    _digest(expected)
    _keys(manifest, {"version", "task", "rows", "frozen_at", "provenance",
                     "formal_gate_advanced", "prediction_sha256"})
    _require(manifest["prediction_sha256"] == expected, "caller prediction pin mismatch")
    rebuilt = freeze_predictions(manifest["task"], manifest["rows"], frozen_at=manifest["frozen_at"])
    _require(canonical_json(rebuilt) == canonical_json(manifest), "invalid or mutated manifest")
    return rebuilt


def _metrics(rows, arm, epsilon):
    if not rows:
        return None
    ps, ys = [r["p"][arm] for r in rows], [r["y"] for r in rows]
    positives = [i for i, y in enumerate(ys) if y]
    negatives = [i for i, y in enumerate(ys) if not y]
    def subset(indices):
        return binary_brier([ps[i] for i in indices], [ys[i] for i in indices]) if indices else None
    return {"n": len(rows), "positive": len(positives), "negative": len(negatives),
            "brier": binary_brier(ps, ys), "nll": binary_log_loss(ps, ys, epsilon=epsilon),
            "positive_brier": subset(positives), "negative_brier": subset(negatives)}


def _paired(rows, arm, base, t):
    a, b = _metrics(rows, arm, t["epsilon"]), _metrics(rows, base, t["epsilon"])
    if not rows:
        return {"n": 0, "candidate": None, "baseline": None, "brier_ci": None, "nll_ci": None,
                "adverse": 0, "ci_status": "INSUFFICIENT_DATA"}
    c = [(r["p"][arm] - r["y"]) ** 2 for r in rows]
    d = [(r["p"][base] - r["y"]) ** 2 for r in rows]
    cn = [binary_log_loss([r["p"][arm]], [r["y"]], epsilon=t["epsilon"]) for r in rows]
    dn = [binary_log_loss([r["p"][base]], [r["y"]], epsilon=t["epsilon"]) for r in rows]
    dates = [r["origin"][:10] for r in rows]
    days = sorted(set(dates))
    available = len(days) >= 2 * t["block_length"]
    kwargs = dict(groups=dates, block_length=t["block_length"], replicates=t["replicates"], seed=t["seed"])
    span = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days + 1
    return {"n": len(rows), "candidate": a, "baseline": b, "adverse": sum(x > y for x, y in zip(c, d)),
            "date_groups": len(days), "calendar_gap_days": span-len(days),
            "brier_ci": paired_block_bootstrap(c, d, **kwargs) if available else None,
            "nll_ci": paired_block_bootstrap(cn, dn, **kwargs) if available else None,
            "ci_status": "DESCRIPTIVE_OBSERVED_DATE_BLOCKS" if available else "INSUFFICIENT_DATE_GROUPS"}


def evaluate_frozen(manifest, expected_prediction_sha256, labels, *, released_at):
    """Only caller-supplied first labels; never an adaptive model or calibrator.

    All arms use the same complete-case rows for the primary comparison.
    Missing or abstaining rows stay in denominators. Source subgroup reports
    are separated; CI samples whole observed UTC-origin date positions.
    """
    m = _verify(manifest, expected_prediction_sha256)
    t = m["task"]
    released_at = _utc(released_at)
    _require(released_at > m["frozen_at"], "label release must follow freeze")
    _require(type(labels) is list and len(labels) <= len(m["rows"]), "invalid release length")
    by_id = {r["event_id"]:r for r in m["rows"]}
    seen = {}
    for raw in labels:
        _keys(raw, LABEL_KEYS)
        eid = _name(raw["event_id"])
        _require(eid in by_id and eid not in seen, "unknown or duplicate label event")
        y = raw["y"]
        _require(y is None or (type(y) is int and y in (0,1)), "invalid binary label")
        if y is None:
            _require(raw["available_at"] is None and raw["version_sha"] is None, "unknown label metadata")
        else:
            av = _utc(raw["available_at"])
            _digest(raw["version_sha"])
            _require(by_id[eid]["target_end"] <= av < released_at, "label unavailable before release")
        seen[eid] = y
    known = [{**r, "y": seen[r["event_id"]]} for r in m["rows"] if seen.get(r["event_id"]) is not None]
    paired = [r for r in known if all(r["p"][a] is not None for a in t["arms"])]
    groups = {}
    for group in t["holdout_groups"]:
        subset = [r for r in paired if r["source_group"] == group]
        groups[group] = {"requested": sum(r["source_group"] == group for r in m["rows"]),
                         "known_labels": sum(r["source_group"] == group for r in known),
                         "complete_case": len(subset),
                         "comparisons":{a:_paired(subset,a,t["baseline"],t) for a in t["arms"] if a != t["baseline"]}}
    body = {"version": VERSION, "prediction_sha256": expected_prediction_sha256,
            "label_release_sha256": fingerprint({"released_at": released_at, "labels": sorted(labels,key=lambda x:x["event_id"])}),
            "scope": t["scope"], "released_at": released_at, "requested": len(m["rows"]),
            "known_labels": len(known), "missing_labels": len(m["rows"])-len(known),
            "complete_case": len(paired), "known_abstention_any_arm":len(known)-len(paired),
            "source_status_counts": {k:sum(r["source_status"]==k for r in m["rows"]) for k in ("VERIFIED","PROXY","UNKNOWN","SYNTHETIC")},
            "arm_coverage":{a:sum(r["p"][a] is not None for r in m["rows"]) for a in t["arms"]},
            "comparisons":{a:_paired(paired,a,t["baseline"],t) for a in t["arms"] if a != t["baseline"]},
            "source_groups":groups, "formal_gate_advanced":False,
            "limitation":"DESCRIPTIVE_RESEARCH_ONLY_CALLER_DECLARED_LABEL_VERSION_AND_TIMESTAMPS"}
    return {**body, "report_sha256":fingerprint(body)}
