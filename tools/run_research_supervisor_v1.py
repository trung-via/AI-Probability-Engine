"""Explicit bounded supervisor CLI. No automatic recovery or external fetch."""
import argparse
import sqlite3
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from ape.core import canonical_json, parse_json
from ape.research_supervisor_v1 import (initialize_batch,run_batch,read_checkpoint,
                                       read_receipts,pause,resume,verify_pinned_receipts,MAX_PLAN_BYTES)


def load(path):
    with Path(path).open("rb") as f:raw=f.read(MAX_PLAN_BYTES+1)
    if len(raw)>MAX_PLAN_BYTES:raise ValueError("bounded input")
    return parse_json(raw.decode("utf8"))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    for name in ("init","run","pause","resume","inspect","receipts","verify-pins"):
        a=sub.add_parser(name);a.add_argument("--queue",required=True)
        if name=="init":
            for k in ("payload","source","memory","budget","job-seconds","proposal"):a.add_argument("--"+k,required=True)
            a.add_argument("--raw");a.add_argument("--fresh-only",action="store_true")
        if name=="run":a.add_argument("--steps",type=int,default=5)
        if name in ("run","pause","resume","verify-pins"):a.add_argument("--expected-checkpoint-sha256",required=name=="verify-pins")
        if name=="verify-pins":
            a.add_argument("--expected-decision-sha256",required=True);a.add_argument("--expected-run-sha256",required=True)
            a.add_argument("--expected-historical-code-sha256");a.add_argument("--expected-historical-ledger-sha256")
    x=p.parse_args(argv)
    try:
        if x.action=="init":
            r=initialize_batch(x.queue,load(x.payload),load(x.source),load(x.memory),load(x.budget),
                               load(x.job_seconds),load(x.proposal),raw_path=x.raw,require_new=x.fresh_only)
        elif x.action=="run":r=run_batch(x.queue,step_limit=x.steps,expected_checkpoint_sha256=x.expected_checkpoint_sha256)
        elif x.action=="pause":r=pause(x.queue,expected_checkpoint_sha256=x.expected_checkpoint_sha256)
        elif x.action=="resume":r=resume(x.queue,expected_checkpoint_sha256=x.expected_checkpoint_sha256)
        elif x.action=="inspect":r=read_checkpoint(x.queue)
        elif x.action=="verify-pins":r=verify_pinned_receipts(x.queue,expected_checkpoint_sha256=x.expected_checkpoint_sha256,expected_decision_sha256=x.expected_decision_sha256,expected_run_sha256=x.expected_run_sha256,expected_historical_code_sha256=x.expected_historical_code_sha256,expected_historical_ledger_sha256=x.expected_historical_ledger_sha256)
        else:r=read_receipts(x.queue)
        print(canonical_json(r));return 0
    except (OSError,ValueError,KeyError,TypeError,RecursionError,sqlite3.Error,ImportError):
        print("Supervisor refused invalid, unavailable or incompatible local input.",file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())