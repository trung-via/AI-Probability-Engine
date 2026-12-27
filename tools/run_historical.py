"""Historical binary workflow CLI. Separate issue and reconcile files."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ape.core import parse_json
from ape.historical import issue, reconcile, summarize, write_once


def load(path):
    return parse_json(Path(path).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("issue")
    p.add_argument("input")
    p.add_argument("output")
    p = sub.add_parser("reconcile")
    p.add_argument("issuance")
    p.add_argument("observations")
    p.add_argument("reconciled_at")
    p.add_argument("output")
    p = sub.add_parser("summarize")
    p.add_argument("output")
    p.add_argument("reconciliations", nargs="+")
    args = parser.parse_args()
    if args.command == "issue":
        result = issue(**load(args.input))
    elif args.command == "reconcile":
        result = reconcile(load(args.issuance), load(args.observations),
                           reconciled_at=args.reconciled_at)
    else:
        result = summarize([load(p) for p in args.reconciliations])
    print(write_once(args.output, result))


if __name__ == "__main__":
    main()
