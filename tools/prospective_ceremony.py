"""Synthetic-only, offline prospective commitment/receipt preflight (not an attestation)."""
import argparse
from pathlib import Path
import re
import sys

from ape.core import canonical_json, fingerprint, parse_json, timestamp
from ape.mathematics import _probability, binary_brier, binary_log_loss

VERSION = "ape-g04-r4-synthetic"
REPOSITORY = "trung-via/AI-Probability-Engine"
GATE = "CONDITIONAL_EXTERNAL_CUSTODY_UNVERIFIED"
RECEIPT_STATUS = "UNVERIFIED_EXTERNAL_RECEIPT"
MIN_ROWS = 20
MAX_ROWS = 10_000
MAX_JSON_BYTES = 16 * 1024 * 1024
DIGEST_FIELDS = ("protocol_digest", "candidate_digest", "baseline_digest", "code_digest",
                 "config_digest", "feature_source_digest", "outcome_source_digest")
MANIFEST_FIELDS = ("version", "synthetic_only", "batch_id", "cutoff", "issued_at",
                   "epsilon", "rows", *DIGEST_FIELDS)


def _fields(obj, fields):
    if type(obj) is not dict or set(obj) != set(fields):
        raise ValueError("invalid field set")


def _synthetic(obj):
    if obj["version"] != VERSION or obj["synthetic_only"] is not True:
        raise ValueError("synthetic-only version required")


def _id(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        raise ValueError("invalid identifier")
    return value


def _digest(value, length=64):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{" + str(length) + r"}", value):
        raise ValueError("invalid digest")
    return value


def _utc(value):
    if type(value) is not str or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ValueError("canonical UTC seconds required")
    return timestamp(value)


def _prob(value):
    p = _probability(value)
    return 0.0 if p == 0 else p


def _run_id(value):
    if type(value) is not int or not 1 <= value < 2**63:
        raise ValueError("invalid run ID")
    return value


def _manifest(obj):
    _fields(obj, MANIFEST_FIELDS)
    _synthetic(obj)
    if _utc(obj["cutoff"]) > _utc(obj["issued_at"]):
        raise ValueError("cutoff after issue")
    _id(obj["batch_id"])
    for field in DIGEST_FIELDS:
        _digest(obj[field])
    # Scoring convention is frozen, including clipping, before outcomes.
    binary_log_loss([0.5], [0], epsilon=obj["epsilon"])
    rows = obj["rows"]
    if type(rows) is not list or not MIN_ROWS <= len(rows) <= MAX_ROWS:
        raise ValueError("invalid cohort size")
    normalized = {}
    for row in rows:
        _fields(row, ("target_id", "target_start", "target_end", "candidate_p", "baseline_p"))
        key = _id(row["target_id"])
        if key in normalized:
            raise ValueError("duplicate target ID")
        if not _utc(obj["issued_at"]) < _utc(row["target_start"]) < _utc(row["target_end"]):
            raise ValueError("invalid target chronology")
        normalized[key] = {**row, "candidate_p": _prob(row["candidate_p"]),
                           "baseline_p": _prob(row["baseline_p"])}
    return {**obj, "epsilon": float(obj["epsilon"]),
            "rows": [normalized[key] for key in sorted(normalized)]}


def freeze(manifest):
    """Canonical semantic commitment: sorted targets, normalized numeric probabilities."""
    normalized = _manifest(manifest)
    return {"manifest": normalized, "commitment": fingerprint(normalized)}


def _frozen(obj):
    _fields(obj, ("manifest", "commitment"))
    frozen = freeze(obj["manifest"])
    if _digest(obj["commitment"]) != frozen["commitment"]:
        raise ValueError("commitment mismatch")
    return frozen


def check_receipt(frozen, receipt, *, expected_commit_sha, expected_run_id):
    """Check imported evidence shape and binding; NEVER authenticate the receipt."""
    frozen = _frozen(frozen)
    manifest = frozen["manifest"]
    _fields(receipt, ("version", "synthetic_only", "repository", "commit_sha", "run_id",
                      "event", "observed_at", "commitment"))
    _synthetic(receipt)
    if receipt["repository"] != REPOSITORY or receipt["event"] != "push":
        raise ValueError("wrong receipt origin")
    if _digest(receipt["commit_sha"], 40) != _digest(expected_commit_sha, 40):
        raise ValueError("wrong receipt commit")
    if _run_id(receipt["run_id"]) != _run_id(expected_run_id):
        raise ValueError("wrong receipt run")
    if _digest(receipt["commitment"]) != frozen["commitment"]:
        raise ValueError("wrong receipt commitment")
    observed = _utc(receipt["observed_at"])
    if not _utc(manifest["issued_at"]) < observed < min(
            _utc(row["target_start"]) for row in manifest["rows"]):
        raise ValueError("receipt not strictly between issue and earliest target")
    return {"status": RECEIPT_STATUS, "gate": GATE, "synthetic_only": True,
            "commitment": frozen["commitment"], "receipt_digest": fingerprint(receipt)}


def reconcile(frozen, receipt, outcomes, *, expected_commit_sha, expected_run_id):
    """Score the entire frozen synthetic cohort, only with a structurally valid receipt."""
    checked = check_receipt(frozen, receipt, expected_commit_sha=expected_commit_sha,
                            expected_run_id=expected_run_id)
    manifest = _frozen(frozen)["manifest"]
    _fields(outcomes, ("version", "synthetic_only", "commitment", "reconciled_at", "rows"))
    _synthetic(outcomes)
    if _digest(outcomes["commitment"]) != checked["commitment"]:
        raise ValueError("outcome commitment mismatch")
    reconciled = _utc(outcomes["reconciled_at"])
    targets = {row["target_id"]: row for row in manifest["rows"]}
    if reconciled <= max(_utc(row["target_end"]) for row in targets.values()):
        raise ValueError("reconciliation before cohort ends")
    rows = outcomes["rows"]
    if type(rows) is not list or len(rows) != len(targets):
        raise ValueError("incomplete cohort")
    labels = {}
    for row in rows:
        _fields(row, ("target_id", "label", "available_at", "source_digest", "evidence_digest"))
        key = _id(row["target_id"])
        if key not in targets or key in labels:
            raise ValueError("unknown or duplicate outcome")
        if type(row["label"]) is not int or row["label"] not in (0, 1):
            raise ValueError("binary label required")
        if _digest(row["source_digest"]) != manifest["outcome_source_digest"]:
            raise ValueError("outcome source mismatch")
        _digest(row["evidence_digest"])
        if not _utc(targets[key]["target_end"]) <= _utc(row["available_at"]) <= reconciled:
            raise ValueError("invalid outcome availability")
        labels[key] = row
    ordered = sorted(targets)
    y = [labels[key]["label"] for key in ordered]
    aggregate = {"count": len(y)}
    for role in ("candidate", "baseline"):
        p = [targets[key][role + "_p"] for key in ordered]
        aggregate[role] = {"brier": binary_brier(p, y),
                           "log_loss": binary_log_loss(p, y, epsilon=manifest["epsilon"])}
    return {**checked, "status": "SYNTHETIC_RECONCILIATION_PASS",
            "receipt_status": RECEIPT_STATUS, "aggregate": aggregate,
            "outcomes_digest": fingerprint({**outcomes, "rows": [labels[key] for key in ordered]})}


def _load(path):
    with Path(path).open("rb") as handle:
        raw = handle.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("input exceeds limit")
    return parse_json(raw.decode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("freeze").add_argument("--manifest", required=True)
    for name in ("check-receipt", "reconcile"):
        command = commands.add_parser(name)
        command.add_argument("--frozen", required=True)
        command.add_argument("--receipt", required=True)
        command.add_argument("--expected-commit-sha", required=True)
        command.add_argument("--expected-run-id", required=True, type=int)
        if name == "reconcile":
            command.add_argument("--outcomes", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            result = freeze(_load(args.manifest))
        else:
            frozen, receipt = _load(args.frozen), _load(args.receipt)
            expected = {"expected_commit_sha": args.expected_commit_sha,
                        "expected_run_id": args.expected_run_id}
            if args.command == "check-receipt":
                result = check_receipt(frozen, receipt, **expected)
            else:
                result = reconcile(frozen, receipt, _load(args.outcomes), **expected)
        print(canonical_json(result))
        return 0
    except (ValueError, UnicodeError, OSError, TypeError, RecursionError):
        print("synthetic prospective request rejected", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
