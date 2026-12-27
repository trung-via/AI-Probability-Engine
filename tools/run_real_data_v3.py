"""Local, offline V3 data adapter and frozen NASA POWER retrospective consumer."""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from ape.core import parse_json
from ape.historical import write_once
from ape.data_adapter_v3 import (read_raw, ingest, power_manifest, POWER_PRE, POWER_HELD,
                                 prepare_power, reconcile_power)

def load(path):
    return parse_json(Path(path).read_text(encoding="utf-8"))

def snapshot(raw_path,manifest_path):
    return ingest(read_raw(raw_path),load(manifest_path))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("manifest-power");a.add_argument("split",choices=("pre","held"));a.add_argument("raw");a.add_argument("retrieved_at");a.add_argument("output")
    a=sub.add_parser("inspect");a.add_argument("raw");a.add_argument("manifest");a.add_argument("output")
    a=sub.add_parser("prepare");a.add_argument("pre_raw");a.add_argument("pre_manifest");a.add_argument("output")
    a=sub.add_parser("reconcile");a.add_argument("prepared");a.add_argument("prepared_sha256");a.add_argument("pre_raw");a.add_argument("pre_manifest");a.add_argument("held_raw");a.add_argument("held_manifest");a.add_argument("output")
    args=p.parse_args()
    if args.action=="manifest-power":
        span=POWER_PRE if args.split=="pre" else POWER_HELD
        raw=read_raw(args.raw);m=power_manifest(raw,*span,args.retrieved_at)
        ingest(raw,m)  # validate, but never claim historical availability
        value=m
    elif args.action=="inspect":
        value=snapshot(args.raw,args.manifest)
    elif args.action=="prepare":
        value=prepare_power(snapshot(args.pre_raw,args.pre_manifest))
    else:
        value=reconcile_power(load(args.prepared),snapshot(args.pre_raw,args.pre_manifest),
                              snapshot(args.held_raw,args.held_manifest),args.prepared_sha256)
    print(write_once(args.output,value))
if __name__=="__main__":
    main()

