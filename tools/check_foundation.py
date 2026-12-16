"""Minimal checks for foundation draft, not a general JSON Schema evaluator."""
import datetime as dt
import json
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
def timestamp(v):
    t = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    if t.tzinfo is None: raise ValueError("timezone required")
    return t

def check(kind, data):
    schema = json.loads((ROOT / "contracts" / f"{kind}.schema.json").read_text())
    if set(data) != set(schema["required"]): raise ValueError("field set")
    for key, rule in schema["properties"].items():
        v = data[key]
        if "const" in rule and v != rule["const"]: raise ValueError(key)
        if "enum" in rule and v not in rule["enum"]: raise ValueError(key)
        typ = rule.get("type")
        if typ == "string" and (not isinstance(v, str) or len(v) < rule.get("minLength", 0)): raise ValueError(key)
        if typ == "integer" and type(v) is not int: raise ValueError(key)
        if typ == "number" and (type(v) not in (int, float) or not math.isfinite(v)): raise ValueError(key)
        if typ == "array" and (not isinstance(v, list) or any(not isinstance(x,str) or not x for x in v)): raise ValueError(key)
        if "pattern" in rule and not re.fullmatch(rule["pattern"], v): raise ValueError(key)
        if rule.get("format") == "date-time": timestamp(v)
        for op, ok in [("minimum",lambda a,b:a>=b),("maximum",lambda a,b:a<=b),("exclusiveMinimum",lambda a,b:a>b),("exclusiveMaximum",lambda a,b:a<b)]:
            if op in rule and not ok(v,rule[op]): raise ValueError(key)
    if kind=="experiment" and not timestamp(data["train_end"]) < timestamp(data["calibration_end"]) < timestamp(data["test_start"]) <= timestamp(data["cutoff"]): raise ValueError("split order")
    if kind=="prediction" and not timestamp(data["cutoff"]) <= timestamp(data["issued_at"]) < timestamp(data["target_start"]) < timestamp(data["target_end"]): raise ValueError("prediction order")

def main():
    for kind in ("dataset","experiment","prediction","decision"):
        check(kind,json.loads((ROOT/"examples"/f"{kind}.json").read_text()))
    assert len(list((ROOT/"skills").glob("*/SKILL.md"))) == 15
    for doc in ["CHARTER","CONSTITUTION","ARCHITECTURE","RESEARCH_EVIDENCE","ACCEPTANCE","ROADMAP","OPERATIONS"]:
        assert (ROOT/"docs"/f"{doc}.md").stat().st_size > 100
    assert math.comb(45,6) == 8145060
    print("PASS: 4 foundation example contracts; 15 local skill drafts; 7 documents; lottery combinatorics.")
    print("LIMITATION: no scientific benchmark, dependency compatibility, live data, or validator custody tested.")

if __name__ == "__main__":
    main()
