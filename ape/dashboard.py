"""Read-only summaries of verified exploratory receipts and closed R1 databases."""
import argparse
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import stat
import sys

from .core import canonical_json, fingerprint, parse_json
from .research_memory import (_EXPLORATORY_DISPOSITIONS, verify_exploratory_receipt,
                              verify_typed_evidence)

MAX_RECEIPTS = 128
MAX_RECEIPT_BYTES = 64 * 1024
MAX_REGISTRY_BYTES = 64 * 1024 * 1024
_KINDS = frozenset(("binary", "quantile"))
_VERSION = "APE.ExploratoryDashboard.v1"


def summarize_receipts(receipts):
    """Verify every bounded receipt; aggregate counts, not pooled scientific scores."""
    if type(receipts) not in (list, tuple) or len(receipts) > MAX_RECEIPTS:
        raise ValueError("expected bounded receipt sequence")
    by_kind, by_disposition = Counter(), Counter()
    digests = set()
    totals = dict.fromkeys(("trial_count", "paired_count", "adverse_count"), 0)
    for receipt in receipts:
        item = verify_exploratory_receipt(receipt)
        digest = item["receipt_sha256"]
        if digest in digests:
            raise ValueError("duplicate exploratory receipt")
        digests.add(digest)
        by_kind[item["kind"]] += 1
        by_disposition[item["disposition"]] += 1
        for key in totals:
            totals[key] += item[key]
    body = {
        "version": _VERSION, "receipt_count": len(digests),
        "by_kind": dict(sorted(by_kind.items())),
        "by_disposition": dict(sorted(by_disposition.items())),
        **totals, "receipt_sha256s": sorted(digests),
        "formal_gates_advanced": False,
    }
    return {**body, "report_sha256": fingerprint(body)}


def _count(value):
    return type(value) is int and value >= 0


def _digest(value):
    return (type(value) is str and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def _counts(value, allowed, n):
    return (type(value) is dict
            and all(type(k) is str and k in allowed and _count(v) and v > 0
                    for k, v in value.items())
            and sum(value.values()) == n)


def render_markdown(report):
    """Render only canonical aggregate fields; reject malformed or altered reports."""
    required = {"version", "receipt_count", "by_kind", "by_disposition",
                "trial_count", "paired_count", "adverse_count", "receipt_sha256s",
                "formal_gates_advanced", "report_sha256"}
    if (type(report) is not dict or set(report) != required
            or any(type(k) is not str for k in report)
            or type(report["version"]) is not str or report["version"] != _VERSION
            or report["formal_gates_advanced"] is not False
            or not all(_count(report[k]) for k in
                       ("receipt_count", "trial_count", "paired_count", "adverse_count"))
            or report["receipt_count"] > MAX_RECEIPTS
            or report["adverse_count"] > report["paired_count"]
            or (report["receipt_count"] == 0 and any(report[k] for k in
                ("trial_count", "paired_count", "adverse_count")))
            or (report["paired_count"] and not report["trial_count"])):
        raise ValueError("invalid exploratory dashboard report")
    n = report["receipt_count"]
    ds = report["receipt_sha256s"]
    if (not _counts(report["by_kind"], _KINDS, n)
            or not _counts(report["by_disposition"], _EXPLORATORY_DISPOSITIONS, n)
            or type(ds) is not list or len(ds) != n
            or not all(_digest(d) for d in ds) or sorted(set(ds)) != ds
            or not _digest(report["report_sha256"])
            or fingerprint({k: v for k, v in report.items() if k != "report_sha256"})
            != report["report_sha256"]):
        raise ValueError("invalid exploratory dashboard content or digest")
    # Each receipt outside the two explicitly unscored dispositions must
    # carry at least one paired case and one attempted trial.
    scored_minimum = sum(v for k, v in report["by_disposition"].items()
                         if k not in ("INSUFFICIENT_DATA", "PROSPECTIVE_PILOT_ACCUMULATING"))
    if scored_minimum > min(report["paired_count"], report["trial_count"]):
        raise ValueError("impossible exploratory dashboard counts")
    lines = [
        "# APE exploratory evidence dashboard", "",
        "**Exploratory counts only; no scientific gate, live edge, independent custody or pooled score established.**",
        "Counts sum supplied receipts; overlapping trials/cases may be counted more than once.", "",
        "| Metric | Count |", "|---|---:|",
    ]
    for label, key in (("Receipts", "receipt_count"), ("Attempted trials", "trial_count"),
                       ("Paired cases", "paired_count"), ("Adverse cases", "adverse_count")):
        lines.append(f"| {label} | {report[key]} |")
    for group in ("by_kind", "by_disposition"):
        lines.extend(["", f"## {group.replace('_', ' ').capitalize()}",
                      "| Category | Count |", "|---|---:|"])
        lines.extend(f"| {key} | {count} |" for key, count in sorted(report[group].items()))
    lines.extend(["", "Formal gates advanced: **False**", "",
                  f"Report SHA-256: `{report['report_sha256']}`", "", "Receipt SHA-256s:"])
    lines.extend(f"- `{d}`" for d in ds)
    return "\n".join(lines)


def summarize_typed_evidence(references):
    """Index declared attempt references without summing losses or sample sizes."""
    if type(references) not in (list, tuple) or not 1 <= len(references) <= MAX_RECEIPTS:
        raise ValueError("expected bounded nonempty typed evidence sequence")
    rows = [verify_typed_evidence(reference) for reference in references]
    for key in ("attempt_id", "reference_sha256", "evidence_sha256"):
        if len({row[key] for row in rows}) != len(rows):
            raise ValueError("duplicate typed evidence attempt or source")
    body = {"version": "APE.TypedEvidenceDashboard.v1", "attempt_count": len(rows),
            "attempts": sorted(rows, key=lambda row: row["attempt_id"]),
            "formal_gates_advanced": False}
    return {**body, "report_sha256": fingerprint(body)}


def render_typed_evidence(report):
    """Render canonical reference metadata with no raw paths or pooled counts."""
    if (type(report) is not dict or "attempts" not in report
            or canonical_json(report) != canonical_json(summarize_typed_evidence(report["attempts"]))):
        raise ValueError("invalid typed evidence dashboard report")
    lines = ["# APE typed exploratory evidence index", "",
             "**Declared references only; digest integrity is not authentication,",
             "scientific validation, prospective proof or a formal gate.**",
             "Counts and comparisons are per attempt, not independent totals or pooled scores.", "",
             f"Attempts: {report['attempt_count']}", ""]
    for row in report["attempts"]:
        lines.extend([f"## {row['attempt_id']} - {row['status']}", "",
                      f"Family: {row['family']}; cohort: {row['cohort']}",
                      f"Protocol SHA-256: `{row['protocol_sha256']}`",
                      f"Archive SHA-256: `{row['archive_sha256']}`",
                      f"Evidence member SHA-256: `{row['evidence_sha256']}`",
                      f"Reference SHA-256: `{row['reference_sha256']}`"])
        if row["status"] == "PRE_DATA_NO_SCORE":
            lines.extend([f"Failure reason: {row['failure_reason']}",
                          "No evaluation, model/data commitment or score asserted.", ""])
            continue
        lines.extend([f"Evaluation unit: {row['evaluation_unit']}",
                      "Counts: " + ", ".join(f"{key}={value}" for key, value in sorted(row["counts"].items())),
                      "", "| Metric | Candidate | Comparator | Interval provenance |",
                      "|---|---|---|---|"])
        for comparison in row["comparisons"]:
            interval = comparison["interval"]
            provenance = ("not declared" if interval is None else
                          f"{interval['method']} / {interval['member_key']} / `{interval['evidence_sha256']}`")
            lines.append(f"| {comparison['metric_id']} | {comparison['candidate']} | "
                         f"{comparison['comparator']} | {provenance} |")
        lines.append("")
    lines.extend(["Formal gates advanced: **False**", "",
                  f"Report SHA-256: `{report['report_sha256']}`"])
    return "\n".join(lines)


def _regular_size(path, cap):
    st = path.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
        raise ValueError("not a bounded regular local file")
    return st


def read_receipts(paths):
    """Read one receipt object per file, enforcing bytes before JSON parsing."""
    if type(paths) not in (list, tuple) or not 1 <= len(paths) <= MAX_RECEIPTS:
        raise ValueError("expected bounded receipt file sequence")
    receipts = []
    for raw_path in paths:
        path = Path(raw_path)
        _regular_size(path, MAX_RECEIPT_BYTES)
        with path.open("rb") as handle:
            raw = handle.read(MAX_RECEIPT_BYTES + 1)
        if len(raw) > MAX_RECEIPT_BYTES:
            raise ValueError("receipt file exceeds size limit")
        receipts.append(parse_json(raw.decode("utf-8")))
    return receipts


def summarize_registry(path):
    """Count R1 records in a CLOSED regular SQLite snapshot, never instantiate Registry.

    A live/WAL/journal DB is intentionally unsupported: immutable mode has no
    lock/sidecar writes and assumes quiescent bytes. Copy a stopped Registry
    snapshot via the existing owner workflow if needed. Counts aren't row-level
    evidence verification.
    """
    path = Path(path).resolve(strict=True)
    before = _regular_size(path, MAX_REGISTRY_BYTES)
    sidecars = [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]
    if any(p.exists() for p in sidecars):
        raise ValueError("registry requires closed snapshot without SQLite sidecars")
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
        connection.execute("PRAGMA query_only=ON")
        if connection.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]:
            raise ValueError("registry integrity check failed")
        expected = {"experiments": ("research_id", "fingerprint", "payload"),
                    "runs": ("research_id", "fingerprint", "report")}
        rows = connection.execute(
            "SELECT name, type FROM sqlite_master WHERE name IN ('experiments', 'runs')"
        ).fetchall()
        if set(rows) != {(name, "table") for name in expected}:
            raise ValueError("registry tables missing or invalid")
        for name, fields in expected.items():
            # R1 creates exactly three TEXT columns, a research_id primary
            # key, and NOT NULL fingerprint/body. Include hidden/generated
            # columns in the inventory, not just names from table_info.
            columns = connection.execute(f"PRAGMA table_xinfo({name})").fetchall()
            expected_columns = [(index, field, "TEXT", int(index > 0), None,
                                 int(index == 0), 0)
                                for index, field in enumerate(fields)]
            if columns != expected_columns:
                raise ValueError("registry table schema invalid")
            foreign_keys = connection.execute(f"PRAGMA foreign_key_list({name})").fetchall()
            expected_fk = ([(0, 0, "experiments", "research_id", "research_id",
                             "NO ACTION", "NO ACTION", "NONE")] if name == "runs" else [])
            if foreign_keys != expected_fk:
                raise ValueError("registry foreign key schema invalid")
            # SQLite TEXT PRIMARY KEY alone permits NULL in rowid tables,
            # but a Registry API research ID is never NULL.
            if connection.execute(f"SELECT 1 FROM {name} WHERE research_id IS NULL LIMIT 1").fetchone():
                raise ValueError("registry research ID missing")
        registered = connection.execute("SELECT COUNT(*) FROM experiments").fetchone()[0]
        runs = connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        if runs > registered or connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("registry references invalid")
    after = _regular_size(path, MAX_REGISTRY_BYTES)
    if ((before.st_size, before.st_mtime_ns, before.st_ino) !=
            (after.st_size, after.st_mtime_ns, after.st_ino) or any(p.exists() for p in sidecars)):
        raise ValueError("registry snapshot changed during read")
    return {"registered_count": registered, "run_count": runs}


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if any(arg == "--typed-evidence" or arg.startswith("--typed-evidence=") for arg in arguments):
        # A separate input lane prevents accidental v1/typed double-counting.
        # Do not alter v1 parsing, usage, error or output contracts.
        class TypedParser(argparse.ArgumentParser):
            def error(self, message):
                raise ValueError("invalid typed evidence arguments")

        parser = TypedParser(description="Read-only typed exploratory evidence index")
        parser.add_argument("--typed-evidence", nargs="+", action="append", required=True, metavar="FILE")
        try:
            args = parser.parse_args(arguments)
            if len(args.typed_evidence) != 1:
                raise ValueError("specify the typed evidence input list once")
            markdown = render_typed_evidence(summarize_typed_evidence(read_receipts(args.typed_evidence[0])))
        except (OSError, ValueError, RecursionError, TypeError):
            print("APE dashboard refused invalid or unavailable input.", file=sys.stderr)
            return 2
        print(markdown)
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipts", nargs="+", required=True, metavar="FILE")
    parser.add_argument("--registry", metavar="DB")
    args = parser.parse_args(argv)
    try:
        markdown = render_markdown(summarize_receipts(read_receipts(args.receipts)))
        if args.registry:
            counts = summarize_registry(args.registry)
            markdown += ("\n\n## Closed R1 registry snapshot (counts only, not receipt verification)\n"
                         f"| Metric | Count |\n|---|---:|\n"
                         f"| Registered | {counts['registered_count']} |\n"
                         f"| Runs | {counts['run_count']} |")
    except (OSError, ValueError, sqlite3.Error, RecursionError, TypeError):
        # No private input path, raw content or partial report on failure.
        print("APE dashboard refused invalid or unavailable input.", file=sys.stderr)
        return 2
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
