"""CLI for one bounded offline V2 research batch."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ape import research_supervisor_v2 as v

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="cmd",required=True)
    def add(name,pin=False):
        q=sub.add_parser(name);q.add_argument("--queue",required=True)
        if pin:q.add_argument("--pin",required=True)
        return q
    q=add("init")
    for k in ("payload","source","memory","transfer","budget","seconds","raw"):q.add_argument("--"+k,required=True)
    q.add_argument("--allow-transform-amendment",action="store_true")
    q=add("init-tech")
    for k in ("items","budget","raw-paths"):q.add_argument("--"+k,required=True)
    q=add("amend",True);q.add_argument("--amendment",required=True)
    q=add("attach",True)
    for k in ("payload","source","raw","freeze-ref","freeze-hypothesis-sha256"):q.add_argument("--"+k,required=True)
    q.add_argument("--freeze-checkpoint-sha256")
    q=add("run",True);q.add_argument("--resource-observation")
    for n in ("pause","resume"):add(n,True)
    add("checkpoint");add("receipts")
    a=p.parse_args()
    if a.cmd=="init":r=v.initialize(a.queue,load(a.payload),load(a.source),load(a.memory),transfer=load(a.transfer),budget=load(a.budget),job_seconds=load(a.seconds),raw_path=a.raw,allow_transform_amendment=a.allow_transform_amendment)
    elif a.cmd=="init-tech":r=v.initialize_technical(a.queue,load(a.items),load(a.budget),raw_paths=load(a.raw_paths))
    elif a.cmd=="amend":r=v.amend_transfer(a.queue,load(a.amendment),expected_checkpoint_sha256=a.pin)
    elif a.cmd=="attach":r=v.attach_transfer(a.queue,load(a.payload),load(a.source),raw_path=a.raw,freeze_ref=a.freeze_ref,freeze_hypothesis_sha256=a.freeze_hypothesis_sha256,expected_checkpoint_sha256=a.pin,freeze_checkpoint_sha256=a.freeze_checkpoint_sha256)
    elif a.cmd=="run":r=v.run_next(a.queue,expected_checkpoint_sha256=a.pin,resource_observation=load(a.resource_observation) if a.resource_observation else None)
    elif a.cmd in ("pause","resume"):r={"run":v.run_next,"pause":v.pause,"resume":v.resume}[a.cmd](a.queue,expected_checkpoint_sha256=a.pin)
    else:r={"checkpoint":v.read_checkpoint,"receipts":v.read_receipts}[a.cmd](a.queue)
    print(json.dumps(r,ensure_ascii=True,sort_keys=True))

if __name__=="__main__":main()
