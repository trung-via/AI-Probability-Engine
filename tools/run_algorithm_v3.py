"""Optional V3 native algorithm CLI; immutable historical-only outputs."""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from ape.core import parse_json
from ape.historical import write_once
from ape.algorithm_walk_v3 import run,demo_fixture
from ape.algorithm_registry_v3 import inventory,dependencies,backlog

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("run");p.add_argument("input");p.add_argument("output")
    for name in ("demo","fixture","registry","dependencies","backlog"):
        sub.add_parser(name).add_argument("output")
    a=parser.parse_args()
    if a.action=="run":value=run(parse_json(Path(a.input).read_text(encoding="utf-8")))
    elif a.action=="demo":value=run(demo_fixture())
    else:value={"fixture":demo_fixture,"registry":inventory,"dependencies":dependencies,"backlog":backlog}[a.action]()
    print(write_once(a.output,value))

if __name__=="__main__":main()
