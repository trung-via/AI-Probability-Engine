"""Offline validator ledger. Storage/identity isolation MUST be provided externally.

No model execution, networking, trusted timestamping or independent attestation.
Do not run this module under a research principal for actual hidden data.
"""
import argparse
from contextlib import closing
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys

from .core import ROOT, canonical_json, fingerprint, parse_json
from .mathematics import _probability, _integer, binary_brier, binary_log_loss

VERSION = "ape-custody-r2"
MIN_TEST_ROWS = 20  # Engineering floor against trivial singleton disclosure, NOT statistical power.
MAX_TEST_ROWS = 100_000
MAX_JSON_BYTES = 32 * 1024 * 1024
DIGEST_FIELDS = ("candidate_digest", "model_digest", "code_digest", "config_digest")


class CustodyError(ValueError):
    """Generic, safe rejection; no submitted values or outcome details."""


def _reject():
    raise CustodyError("custody request rejected")


def _fields(obj, fields):
    if type(obj) is not dict or set(obj) != set(fields):
        _reject()


def _id(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        _reject()
    return value


def _sha(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        _reject()
    return value


def _rows(rows, *, labels):
    if type(rows) is not list or not MIN_TEST_ROWS <= len(rows) <= MAX_TEST_ROWS:
        _reject()
    result = {}
    for row in rows:
        if type(row) not in (list, tuple) or len(row) != 2:
            _reject()
        key = _id(row[0])
        if key in result:
            _reject()
        try:
            result[key] = _integer(row[1], "label", 0, 1) if labels else _probability(row[1])
        except ValueError:
            _reject()
        # Canonicalize signed zero so mathematically identical retries agree.
        if not labels and result[key] == 0:
            result[key] = 0.0
    return [[k, result[k]] for k in sorted(result)]


def _protocol(obj):
    _fields(obj, ("protocol_id", "protocol_digest", "split_digest", "dataset_digest",
                  "test_ids", "epsilon", "disclosure_policy_digest", "release_decimals"))
    ids = obj["test_ids"]
    if type(ids) is not list or not MIN_TEST_ROWS <= len(ids) <= MAX_TEST_ROWS:
        _reject()
    ids = sorted(_id(v) for v in ids)
    if len(ids) != len(set(ids)):
        _reject()
    eps = obj["epsilon"]
    try:
        binary_log_loss([0.5], [0], epsilon=eps)
    except ValueError:
        _reject()
    try:
        decimals = _integer(obj["release_decimals"], "release precision", 0, 4)
    except ValueError:
        _reject()
    return {"protocol_id": _id(obj["protocol_id"]),
            **{key: _sha(obj[key]) for key in ("protocol_digest", "split_digest", "dataset_digest")},
            "test_ids": ids, "epsilon": float(eps), "version": VERSION,
            "disclosure_policy_digest": _sha(obj["disclosure_policy_digest"]),
            "release_decimals": decimals}


def _secure_path(path):
    """Defense in depth for a pre-provisioned private directory; not identity proof."""
    p = Path(path).expanduser().absolute()
    if p.is_symlink():
        _reject()
    p = p.resolve()
    if p.is_relative_to(ROOT.resolve()) or not p.parent.is_dir():
        _reject()
    if os.name == "posix":
        parent = p.parent.stat()
        if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o077:
            _reject()
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError:
        pass
    st = p.stat()
    if not stat.S_ISREG(st.st_mode):
        _reject()
    if os.name == "posix" and (st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077):
        _reject()
    return p


_SCHEMA = """
CREATE TABLE IF NOT EXISTS protocols (
    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, outcomes TEXT NOT NULL,
    salt TEXT NOT NULL, commitment TEXT NOT NULL,
    outcome_fingerprint TEXT NOT NULL UNIQUE,
    freeze_request TEXT, receipt TEXT, report TEXT, report_digest TEXT,
    release_approval_digest TEXT, private_scores TEXT, private_scores_digest TEXT
);
CREATE TABLE IF NOT EXISTS reserved_ids (
    id TEXT PRIMARY KEY, protocol TEXT NOT NULL REFERENCES protocols(id)
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    operation TEXT NOT NULL, status TEXT NOT NULL, protocol TEXT
);
PRAGMA user_version=1;
"""


class Ledger:
    """One immutable freeze and report per protocol, atomic across processes.

    Identical release retries retrieve the previously persisted report; they
    do not score again. Direct DB access or restoration of old snapshots is
    outside this application's trust boundary.
    """
    def __init__(self, path):
        try:
            self.path = _secure_path(path)
            with closing(self._connect()) as c:
                if c.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                    _reject()
                c.executescript(_SCHEMA)
        except (OSError, sqlite3.Error, TypeError, RuntimeError):
            _reject()

    def _connect(self):
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=FULL")
        return c

    def _transaction(self, operation, request, action):
        """Successful state and audit commit together; rejected requests are audited
        without recording arbitrary request values or outcome identities."""
        try:
            with closing(self._connect()) as c:
                c.execute("BEGIN IMMEDIATE")
                try:
                    result, protocol, status = action(c, request)
                    c.execute("INSERT INTO audit(operation,status,protocol) VALUES(?,?,?)",
                              (operation, status, protocol))
                    c.commit()
                    return result
                except (ValueError, sqlite3.IntegrityError, TypeError, KeyError, IndexError):
                    c.rollback()
                    c.execute("INSERT INTO audit(operation,status) VALUES(?,?)",
                              (operation, "rejected"))
                    _reject()
        except (sqlite3.Error, OSError):
            _reject()

    @staticmethod
    def _view(row):
        info = parse_json(row["metadata"])
        return {**info, "sealed_commitment": row["commitment"]}

    @staticmethod
    def _load(c, identifier):
        row = c.execute("SELECT * FROM protocols WHERE id=?", (_id(identifier),)).fetchone()
        if row is None:
            _reject()
        if fingerprint({"salt": row["salt"], "outcomes": parse_json(row["outcomes"])}) != row["commitment"]:
            _reject()
        if fingerprint(parse_json(row["outcomes"])) != row["outcome_fingerprint"]:
            _reject()
        return row

    def register(self, request):
        """Validator only: register protocol metadata and private labels."""
        def action(c, obj):
            _fields(obj, ("protocol", "outcomes"))
            info = _protocol(obj["protocol"])
            outcomes = _rows(obj["outcomes"], labels=True)
            if [row[0] for row in outcomes] != info["test_ids"]:
                _reject()
            identifier = info["protocol_id"]
            prior = c.execute("SELECT * FROM protocols WHERE id=?", (identifier,)).fetchone()
            if prior is not None:
                prior = self._load(c, identifier)
                if prior["metadata"] != canonical_json(info) or prior["outcomes"] != canonical_json(outcomes):
                    _reject()
                return self._view(prior), identifier, "retry"
            salt = secrets.token_hex(32)
            commitment = fingerprint({"salt": salt, "outcomes": outcomes})
            c.execute("INSERT INTO protocols(id,metadata,outcomes,salt,commitment,outcome_fingerprint) VALUES(?,?,?,?,?,?)",
                      (identifier, canonical_json(info), canonical_json(outcomes), salt,
                       commitment, fingerprint(outcomes)))
            c.executemany("INSERT INTO reserved_ids(id,protocol) VALUES(?,?)",
                          ((i, identifier) for i in info["test_ids"]))
            return {**info, "sealed_commitment": commitment}, identifier, "registered"
        return self._transaction("register", request, action)

    def view(self, request):
        def action(c, obj):
            _fields(obj, ("protocol_id",))
            row = self._load(c, obj["protocol_id"])
            return self._view(row), row["id"], "viewed"
        return self._transaction("view", request, action)

    @staticmethod
    def _receipt(frozen):
        receipt = {"protocol_id": frozen["protocol_id"], "view_digest": frozen["view_digest"],
                   "prediction_digest": fingerprint(frozen["predictions"]),
                   **{k: frozen[k] for k in DIGEST_FIELDS}}
        receipt["freeze_digest"] = fingerprint(frozen)
        return receipt

    def freeze(self, request):
        """Accept inert prediction data only, never execute submitted model code."""
        def action(c, obj):
            _fields(obj, ("protocol_id", "view_digest", "predictions", *DIGEST_FIELDS))
            row = self._load(c, obj["protocol_id"])
            view = self._view(row)
            if _sha(obj["view_digest"]) != fingerprint(view):
                _reject()
            predictions = _rows(obj["predictions"], labels=False)
            if [v[0] for v in predictions] != view["test_ids"]:
                _reject()
            frozen = {"protocol_id": row["id"], "view_digest": obj["view_digest"],
                      "predictions": predictions, **{k: _sha(obj[k]) for k in DIGEST_FIELDS}}
            receipt = self._receipt(frozen)
            frozen_json, receipt_json = canonical_json(frozen), canonical_json(receipt)
            if row["receipt"] is not None:
                if row["freeze_request"] != frozen_json or row["receipt"] != receipt_json:
                    _reject()
                return receipt, row["id"], "retry"
            c.execute("UPDATE protocols SET freeze_request=?,receipt=? WHERE id=?",
                      (frozen_json, receipt_json, row["id"]))
            return receipt, row["id"], "frozen"
        return self._transaction("freeze", request, action)

    def release(self, request):
        def action(c, obj):
            _fields(obj, ("protocol_id", "freeze_digest", "release_approval_digest"))
            approval = _sha(obj["release_approval_digest"])
            row = self._load(c, obj["protocol_id"])
            if row["receipt"] is None:
                _reject()
            receipt = parse_json(row["receipt"])
            frozen = parse_json(row["freeze_request"])
            view = self._view(row)
            if (_sha(obj["freeze_digest"]) != receipt["freeze_digest"]
                    or self._receipt(frozen) != receipt
                    or frozen["protocol_id"] != row["id"]
                    or fingerprint(view) != receipt["view_digest"]
                    or fingerprint(frozen["predictions"]) != receipt["prediction_digest"]):
                _reject()
            if row["report"] is not None:
                report = parse_json(row["report"])
                if (approval != row["release_approval_digest"]
                        or fingerprint(report) != row["report_digest"]
                        or fingerprint(parse_json(row["private_scores"])) != row["private_scores_digest"]):
                    _reject()
                return report, row["id"], "retry"
            p = [v for _, v in frozen["predictions"]]
            y = [v for _, v in parse_json(row["outcomes"])]
            scores = {"brier": binary_brier(p, y),
                      "log_loss": binary_log_loss(p, y, epsilon=view["epsilon"])}
            report = {"version": VERSION, **receipt,
                      "sealed_commitment": view["sealed_commitment"],
                      "count": len(p), **{k: round(v, view["release_decimals"]) for k, v in scores.items()},
                      "epsilon": view["epsilon"], "release_decimals": view["release_decimals"],
                      "disclosure_policy_digest": view["disclosure_policy_digest"],
                      "release_approval_digest": approval}
            c.execute("UPDATE protocols SET report=?,report_digest=?,release_approval_digest=?,private_scores=?,private_scores_digest=? WHERE id=?",
                      (canonical_json(report), fingerprint(report), approval,
                       canonical_json(scores), fingerprint(scores), row["id"]))
            return report, row["id"], "released"
        return self._transaction("release", request, action)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline validator-only ledger")
    parser.add_argument("--db", required=True)
    parser.add_argument("operation", choices=("register", "view", "freeze", "release"))
    parser.add_argument("--input", required=True, help="JSON file on validator machine")
    args = parser.parse_args(argv)
    try:
        with open(args.input, "rb") as f:
            raw = f.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES:
            _reject()
        request = parse_json(raw.decode("utf-8"))
        ledger = Ledger(args.db)
        result = getattr(ledger, args.operation)(request)
        print(canonical_json(result))
        return 0
    except (OSError, ValueError, UnicodeError, sqlite3.Error, RecursionError):
        # Do not echo input path, request content or raw exception details.
        print("custody request rejected", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
