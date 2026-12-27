"""Additive historical-only probabilistic forecast contract (P101).

A finite count target is explicitly bounded; it is not a truncated unbounded
law. Multivariate marginals are distinct from an empirical *joint* ensemble.
Multiple horizons are separate origins/target windows, never an implied joint
temporal law. Content integrity is not proof of real-time availability.
"""
import math
from .core import canonical_json, fingerprint, finite_number, parse_json, timestamp
from .validation import _utc

VERSION = "APE.HistoricalPrediction.v2"
MAX_CLASSES = 256
MAX_LEVELS = 31
MAX_COMPONENTS = 16
MAX_DRAWS = 128
MAX_COUNT = 4096
REPRESENTATIONS = ("binary", "multiclass", "count", "quantile",
                   "joint_empirical", "marginal_quantiles")
STATES = ("PREDICT", "BASELINE", "ABSTAIN")


def fields(obj, names):
    if type(obj) is not dict or set(obj) != set(names):
        raise ValueError("unexpected prediction V2 fields")


def identifier(value):
    if type(value) is not str or not value.strip() or len(value) > 256:
        raise ValueError("bounded nonempty identifier required")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("identifier must be valid Unicode") from exc
    return value


def number(value):
    if not finite_number(value) or float(value) != value:
        raise ValueError("exact finite binary64 number required")
    return float(value) if value else 0.0


def integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("integer outside declared domain")
    return value


def digest(value):
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("invalid SHA256 reference")
    return value


def probability(x):
    x = number(x)
    if not 0 <= x <= 1:
        raise ValueError("probability outside [0,1]")
    return x


def names(values, lower, upper):
    if type(values) is not list or not lower <= len(values) <= upper:
        raise ValueError("name list outside bounds")
    result = [identifier(x) for x in values]
    if len(set(result)) != len(result):
        raise ValueError("duplicate labels or components")
    return result


def levels(values):
    if type(values) is not list or not 2 <= len(values) <= MAX_LEVELS:
        raise ValueError("invalid quantile levels")
    result = [number(v) for v in values]
    if not all(0 < q < 1 for q in result) or any(a >= b for a, b in zip(result, result[1:])):
        raise ValueError("quantile levels must be strictly increasing")
    return result


def vector(values, count, *, ordered=False):
    if type(values) is not list or len(values) != count:
        raise ValueError("vector shape mismatch")
    result = [number(v) for v in values]
    if ordered and any(a > b for a, b in zip(result, result[1:])):
        raise ValueError("crossing quantiles")
    return result


def spec(value):
    """Normalize an explicit target representation and shape."""
    if type(value) is not dict or value.get("kind") not in REPRESENTATIONS:
        raise ValueError("unsupported target representation")
    kind = value["kind"]
    keys = {
        "binary": (), "multiclass": ("classes",), "count": ("max_count",),
        "quantile": ("levels",), "joint_empirical": ("components",),
        "marginal_quantiles": ("components", "levels"),
    }[kind]
    fields(value, ("kind", *keys))
    out = {"kind": kind}
    if "classes" in keys:
        out["classes"] = names(value["classes"], 2, MAX_CLASSES)
    if "max_count" in keys:
        out["max_count"] = integer(value["max_count"], 0, MAX_COUNT)
    if "levels" in keys:
        out["levels"] = levels(value["levels"])
    if "components" in keys:
        out["components"] = names(value["components"], 2, MAX_COMPONENTS)
    return out


def target(value):
    fields(value, ("target_id", "series_id", "target_definition", "origin", "target_start",
                   "target_end", "horizon_seconds", "spec"))
    out = {k: identifier(value[k]) for k in ("target_id", "series_id", "target_definition")}
    out.update({k: _utc(value[k]) for k in ("origin", "target_start", "target_end")})
    if not out["origin"] < out["target_start"] < out["target_end"]:
        raise ValueError("origin must precede nonempty target window")
    duration = (timestamp(out["target_end"]) - timestamp(out["origin"])).total_seconds()
    out["horizon_seconds"] = integer(value["horizon_seconds"], 1, 2**53)
    if duration != out["horizon_seconds"]:
        raise ValueError("registered horizon does not match target end")
    out["spec"] = spec(value["spec"])
    return out


def outcome(shape, value):
    """A null label remains unknown; never a zero/no-event imputation."""
    shape = spec(shape)
    if value is None:
        return None
    kind = shape["kind"]
    if kind == "binary":
        return integer(value, 0, 1)
    if kind == "multiclass":
        if type(value) is not str or value not in shape["classes"]:
            raise ValueError("label outside registered class set")
        return value
    if kind == "count":
        return integer(value, 0, shape["max_count"])
    if kind == "quantile":
        return number(value)
    return vector(value, len(shape["components"]))


def pmf(values, count):
    if type(values) is not list or len(values) != count:
        raise ValueError("probability vector shape mismatch")
    p = [probability(x) for x in values]
    if not math.isclose(math.fsum(p), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("probability vector must sum to one")
    return p


def distribution(shape, value):
    shape = spec(shape)
    kind = shape["kind"]
    if type(value) is not dict or value.get("kind") != kind:
        raise ValueError("distribution representation differs from target")
    out = {"kind": kind}
    if kind == "binary":
        fields(value, ("kind", "p"))
        out["p"] = probability(value["p"])
    elif kind in ("multiclass", "count"):
        axis = "classes" if kind == "multiclass" else "max_count"
        fields(value, ("kind", axis, "probabilities"))
        if value[axis] != shape[axis] or type(value[axis]) is not type(shape[axis]):
            raise ValueError("distribution support differs from target")
        if kind == "multiclass":
            names(value[axis], 2, MAX_CLASSES)
        out[axis] = shape[axis]
        out["probabilities"] = pmf(value["probabilities"],
                                   len(shape[axis]) if kind == "multiclass" else shape[axis] + 1)
    elif kind == "quantile":
        fields(value, ("kind", "levels", "values"))
        if levels(value["levels"]) != shape["levels"]:
            raise ValueError("quantile grids differ")
        out["levels"] = shape["levels"]
        out["values"] = vector(value["values"], len(shape["levels"]), ordered=True)
    else:
        axis = "draws" if kind == "joint_empirical" else "values"
        fields(value, ("kind", "components", axis) if kind == "joint_empirical"
               else ("kind", "components", "levels", axis))
        if names(value["components"], 2, MAX_COMPONENTS) != shape["components"]:
            raise ValueError("component order/shape mismatch")
        out["components"] = shape["components"]
        seq = value[axis]
        if type(seq) is not list:
            raise ValueError("expected list of vectors")
        if kind == "joint_empirical":
            if not 1 <= len(seq) <= MAX_DRAWS:
                raise ValueError("joint ensemble outside declared draw bound")
            out[axis] = [vector(v, len(shape["components"])) for v in seq]
        else:
            if levels(value["levels"]) != shape["levels"] or len(seq) != len(shape["components"]):
                raise ValueError("marginal component/quantile shape mismatch")
            out["levels"] = shape["levels"]
            out[axis] = [vector(v, len(shape["levels"]), ordered=True) for v in seq]
    return out


def seal_prediction(payload):
    """Bind a detached historical-only prediction, including abstentions."""
    fields(payload, ("target", "candidate_id", "baseline_id", "model_id", "model_version",
                     "model_sha256", "source_sha256", "protocol_sha256", "code_sha256",
                     "available_at", "distribution", "state", "reason", "uncertainty",
                     "evidence_lane", "formal_gate_advanced"))
    t = target(payload["target"])
    body = dict(payload)
    body["target"] = t
    for k in ("candidate_id", "baseline_id", "model_id", "model_version", "uncertainty"):
        body[k] = identifier(payload[k])
    for k in ("model_sha256", "source_sha256", "protocol_sha256", "code_sha256"):
        body[k] = digest(payload[k])
    body["available_at"] = _utc(payload["available_at"])
    if body["available_at"] > t["origin"]:
        raise ValueError("prediction uses future availability")
    if payload["state"] not in STATES or payload["evidence_lane"] != "HISTORICAL_ONLY" or payload["formal_gate_advanced"] is not False:
        raise ValueError("invalid status or evidence lane")
    if payload["state"] == "PREDICT":
        if payload["reason"] is not None or body["model_id"] != body["candidate_id"]:
            raise ValueError("prediction cannot disguise fallback")
    else:
        body["reason"] = identifier(payload["reason"])
        if payload["state"] == "BASELINE" and body["model_id"] != body["baseline_id"]:
            raise ValueError("fallback must name actual baseline")
    if payload["state"] == "ABSTAIN":
        if payload["distribution"] is not None:
            raise ValueError("abstention must not contain a distribution")
    else:
        body["distribution"] = distribution(t["spec"], payload["distribution"])
    body["version"] = VERSION
    detached = parse_json(canonical_json(body))
    return {**detached, "prediction_sha256": fingerprint(detached)}


def verify_prediction(value):
    if type(value) is not dict or value.get("version") != VERSION:
        raise ValueError("unsupported prediction contract")
    digest(value.get("prediction_sha256"))
    expected = seal_prediction({k: v for k, v in value.items() if k not in ("version", "prediction_sha256")})
    if canonical_json(expected) != canonical_json(value):
        raise ValueError("prediction content or digest mismatch")
    return expected
