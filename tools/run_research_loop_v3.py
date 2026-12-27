"""Explicit offline CLI for the V3 local research queue; no background schedule."""
import argparse
import pathlib
import sys
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ape.core import canonical_json, parse_json
from ape.research_loop_v3 import (fixture_protocol, initialize_batch, read_checkpoint, run_batch,
                                  MAX_PLAN_BYTES)
from ape.research_memory import verify_research_memory, research_replay_key


def _read_json(path):
    with pathlib.Path(path).open("rb") as handle:
        raw = handle.read(MAX_PLAN_BYTES + 1)
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError("input too large")
    return parse_json(raw.decode("utf-8"))


def demo_tasks(memory):
    """In-code demonstration only. The actual prior memory comes from caller."""
    memory = verify_research_memory(memory)
    record = next((r for r in memory["records"] if r["research_id"] == "P97"), memory["records"][0])
    constraints = [
        {"kind": "OWNER", "source": "APE-PHASE121-150-20261227-01 P142-P145",
         "rule": "Offline synthetic fixtures only; no external effects"},
        {"kind": "SCIENTIFIC", "source": "APE scientific constitution",
         "rule": "Freeze split, baseline and metric, retain negative evidence"},
    ]

    def make(pid, hypothesis, fixture, cost, impact=2, waiting=None,
             scope="SYNTHETIC_OFFLINE", prior=None):
        if prior:
            family, method, cohort = (prior[k] for k in ("family", "method", "cohort"))
            replay = {"research_id": prior["research_id"],
                      "replay_key": research_replay_key(memory, prior["research_id"])}
        else:
            family, method, cohort = ("OFFLINE_DEMO_BINARY", "train label rate", pid)
            replay = None
        proposal = {"proposal_id": pid, "family": family, "method": method, "cohort": cohort,
                    "novelty": "No new element; explicit prior context key" if replay else hypothesis,
                    "material_novelty": replay is None, "replay_of": replay,
                    "decision": "retain baseline if candidate Brier is not better",
                    "cheap_test": "inspect frozen negative receipt before a new question",
                    "information": 2, "transfer": 1, "cost": 1}
        return {"proposal": proposal, "hypothesis": hypothesis, "protocol": fixture_protocol(fixture),
                "execution_scope": scope, "constraints": constraints,
                "impact": impact, "feasibility": 2, "risk": 0, "cost_units": cost,
                "waiting_reason": waiting,
                "reopen_condition": "Review an independently admissible new hypothesis; no automatic unlock"}

    return [
        make("demo-duplicate", "Explicit replay of existing memory context; do not run",
             "NEGATIVE_BINARY_V1", 1, impact=3, prior=record),
        make("demo-waiting", "Hypothetical waiting task", "NEGATIVE_BINARY_V1", 1,
             impact=3, waiting="Required new source rights not established"),
        make("demo-negative", "Fixed public synthetic negative-control study", "NEGATIVE_BINARY_V1", 2, impact=3),
        make("demo-positive", "Different fixed synthetic positive-control study", "POSITIVE_BINARY_V1", 1, impact=2),
        make("demo-budget", "Further fixture cannot fit within this batch", "POSITIVE_BINARY_V1", 4, impact=1),
        make("demo-external", "External effect is outside executor scope", "NEGATIVE_BINARY_V1", 1,
             impact=3, scope="EXTERNAL_OR_UNKNOWN"),
    ]


def run_demo(path, memory):
    tasks = demo_tasks(memory)
    initial = initialize_batch(path, memory, 3, tasks)
    one = run_batch(path, step_limit=1)
    resumed = run_batch(path, recover_interrupted=True)
    repeated = run_batch(path, recover_interrupted=True)
    if canonical_json(resumed) != canonical_json(repeated):
        raise ValueError("resumed completed queue changed")
    return {"initial": initial, "checkpoint_after_one": one, "resumed": resumed,
            "repeat": repeated, "synthetic_fixture_only": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "run", "resume", "inspect", "demo"):
        p = sub.add_parser(name)
        p.add_argument("--queue", required=True)
        if name in ("init", "demo"):
            p.add_argument("--memory", required=True)
        if name == "init":
            p.add_argument("--tasks", required=True)
            p.add_argument("--budget", required=True, type=int)
        if name in ("run", "resume"):
            p.add_argument("--steps", type=int, default=64)
    a = parser.parse_args(argv)
    try:
        if a.action == "init":
            result = initialize_batch(a.queue, _read_json(a.memory), a.budget, _read_json(a.tasks))
        elif a.action == "demo":
            result = run_demo(a.queue, _read_json(a.memory))
        elif a.action == "inspect":
            result = read_checkpoint(a.queue)
        else:
            result = run_batch(a.queue, recover_interrupted=a.action == "resume", step_limit=a.steps)
        print(canonical_json(result))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RecursionError, sqlite3.Error):
        print("Research loop refused invalid or unavailable local input.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
