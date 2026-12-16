"""Stdlib CLI: register a verified dataset/spec, run metadata check, report evidence."""
import argparse
import sqlite3
from .core import load_config, canonical_json
from .research_memory import Registry

def main(argv=None):
    parser = argparse.ArgumentParser(prog="ape")
    parser.add_argument("--db", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register")
    reg.add_argument("--spec", required=True)
    reg.add_argument("--manifest", required=True)
    reg.add_argument("--data", required=True)
    for name in ("run", "report"):
        sub.add_parser(name).add_argument("research_id")
    args = parser.parse_args(argv)
    try:
        registry = Registry(args.db)
        if args.command == "register":
            spec, manifest = load_config(args.spec), load_config(args.manifest)
            digest = registry.register(spec, manifest, args.data)
            result = {"research_id": spec["research_id"], "fingerprint": digest}
        elif args.command == "run":
            result = registry.run(args.research_id)
        else:
            result = registry.report(args.research_id)
        print(canonical_json(result))
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"APE error: {exc}\n")

if __name__ == "__main__":
    raise SystemExit(main())
