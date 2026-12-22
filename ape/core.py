"""Strict foundation contracts and deterministic content fingerprints."""
import datetime as dt
import hashlib
import json
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]

def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

def fingerprint(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()

def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result

def parse_json(text):
    def invalid_constant(value):
        raise ValueError(f"nonfinite JSON constant: {value}")
    def finite_float(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("JSON number outside finite float range")
        return result
    return json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=invalid_constant,
                      parse_float=finite_float)

def finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False

def load_config(path):
    value = parse_json(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("configuration must be an object")
    return value

def code_fingerprint():
    """Fingerprint flat R1 modules and schemas, not every dependency.

    Future subpackages need a new versioned scope; do not change R1 discovery.
    """
    return fingerprint({p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in sorted([*pathlib.Path(__file__).parent.glob("*.py"), *(ROOT / "contracts").glob("*.json")])})

def timestamp(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", v):
        raise ValueError("RFC3339 timestamp required (at most 6 fractional digits)")
    t = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    if t.tzinfo is None: raise ValueError("timezone required")
    return t

def check(kind, data):
    if type(kind) is not str or kind not in {"dataset", "decision", "experiment", "prediction"}:
        raise ValueError("unsupported contract kind")
    if not isinstance(data, dict): raise ValueError("expected object")
    schema = json.loads((ROOT / "contracts" / f"{kind}.schema.json").read_text(encoding="utf-8"))
    if set(data) != set(schema["required"]): raise ValueError("field set")
    for key, rule in schema["properties"].items():
        v = data[key]
        if "const" in rule and v != rule["const"]: raise ValueError(key)
        if "enum" in rule and v not in rule["enum"]: raise ValueError(key)
        typ = rule.get("type")
        if typ == "string" and (not isinstance(v, str) or len(v) < rule.get("minLength", 0)): raise ValueError(key)
        if typ == "integer" and type(v) is not int: raise ValueError(key)
        if typ == "number" and not finite_number(v): raise ValueError(key)
        if typ == "array" and (not isinstance(v, list) or any(not isinstance(x,str) or not x for x in v)): raise ValueError(key)
        if "pattern" in rule and not re.fullmatch(rule["pattern"], v): raise ValueError(key)
        if rule.get("format") == "date-time": timestamp(v)
        for op, ok in [("minimum",lambda a,b:a>=b),("maximum",lambda a,b:a<=b),("exclusiveMinimum",lambda a,b:a>b),("exclusiveMaximum",lambda a,b:a<b)]:
            if op in rule and not ok(v,rule[op]): raise ValueError(key)
    if kind=="experiment" and not timestamp(data["train_end"]) < timestamp(data["calibration_end"]) < timestamp(data["test_start"]) <= timestamp(data["cutoff"]): raise ValueError("split order")
    if kind=="prediction" and not timestamp(data["cutoff"]) <= timestamp(data["issued_at"]) < timestamp(data["target_start"]) < timestamp(data["target_end"]): raise ValueError("prediction order")
