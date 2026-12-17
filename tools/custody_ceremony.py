"""Synthetic G04 operator rehearsal. Observations are not identity attestations."""

import argparse
from contextlib import closing
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from ape.core import canonical_json, code_fingerprint, fingerprint
from ape.custody import Ledger, CustodyError, MIN_TEST_ROWS

VERSION = "ape-g04-r3-synthetic"
MARKER = b"APE PUBLIC NONSECRET SENTINEL "
GATE = "CONDITIONAL_EXTERNAL_CUSTODY_UNVERIFIED"


def _directory(value, *, writable=False):
    p = Path(value)
    if not p.is_absolute() or str(value).startswith(("//", "\\\\")):
        raise ValueError("absolute local directory required")
    p = Path(os.path.abspath(p))
    if p.is_relative_to(ROOT):
        raise ValueError("outside repo required")
    if writable:
        p = p.resolve(strict=True)
        if p.is_relative_to(ROOT) or not p.is_dir():
            raise ValueError("outside repo directory required")
        if os.name == "posix":
            st = p.stat()
            if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
                raise ValueError("existing private directory required")
    return p


def _sentinel(directory, ceremony):
    if not re.fullmatch("[0-9a-f]{32}", ceremony):
        raise ValueError("invalid ceremony ID")
    return directory / ("ape-public-sentinel-" + ceremony + ".txt")


def _source():
    # No caller-supplied source SHA; this is a local observation, not attestation.
    try:
        git = lambda *args: subprocess.run(
            ["git", "-C", str(ROOT), *args], capture_output=True, text=True,
            timeout=10, check=True).stdout.strip()
        sha = git("rev-parse", "--verify", "HEAD")
        if not re.fullmatch("[0-9a-f]{40,64}", sha):
            raise ValueError("invalid git revision")
        dirty = bool(git("status", "--porcelain", "--untracked-files=all"))
    except (OSError, ValueError, subprocess.SubprocessError):
        sha, dirty = None, None
    return {"git_head_observed": sha, "git_dirty_observed": dirty,
            "runtime_fingerprint": code_fingerprint(),
            "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def _evidence(operation, ceremony, **values):
    result = {"version": VERSION, "operation": operation, "ceremony_id": ceremony,
              "synthetic_only": True, "gate": GATE,
              "identity_reported": {"username": getpass.getuser(), "os": os.name,
                                    "uid": os.getuid() if hasattr(os, "getuid") else None},
              "source_observed": _source(), **values}
    return {**result, "record_digest": fingerprint(result)}


def prepare(directory):
    directory = _directory(directory, writable=True)
    ceremony = secrets.token_hex(16)
    marker = _sentinel(directory, ceremony)
    with marker.open("xb") as f:
        f.write(MARKER + ceremony.encode("ascii"))
    return _evidence("prepare", ceremony, status="SENTINEL_CREATED")


def _classify(action):
    try:
        return action()
    except PermissionError:
        return "DENIED"
    except FileNotFoundError:
        return "UNAVAILABLE"
    except OSError:
        return "INCONCLUSIVE"


def _read_marker(path, ceremony):
    # Inspect only the exact fixed-name public sentinel; no private files.
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode):
        return "INCONCLUSIVE_NOT_REGULAR"
    expected = MARKER + ceremony.encode("ascii")
    # For the nonsecret known marker, do not expose content, even on mismatch.
    with path.open("rb") as f:
        return "ACCESSIBLE" if f.read(len(expected)+1) == expected else "INCONCLUSIVE_MISMATCH"


def probe(directory, ceremony):
    directory = _directory(directory)
    path = _sentinel(directory, ceremony)
    def list_directory():
        with os.scandir(directory) as entries:
            next(entries, None)
        return "ACCESSIBLE"
    listing = _classify(list_directory)
    reading = _classify(lambda: _read_marker(path, ceremony))
    if "ACCESSIBLE" in (listing, reading):
        status = "BLOCKED_ACCESSIBLE"
    elif listing == reading == "DENIED":
        status = "DENIAL_OBSERVED_NOT_ATTESTED"
    else:
        status = "INCONCLUSIVE"
    return _evidence("research_probe", ceremony, listing=listing, sentinel_read=reading, status=status)


def rehearse(directory, ceremony):
    directory = _directory(directory, writable=True)
    if _read_marker(_sentinel(directory, ceremony), ceremony) != "ACCESSIBLE":
        raise ValueError("sentinel verification failed")
    # Fresh synthetic-only filenames; never open an existing database as a rehearsal.
    db = directory / ("ape-synthetic-" + ceremony + ".sqlite")
    fd = os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    ids = [f"synthetic-{ceremony}-{i:03}" for i in range(MIN_TEST_ROWS)]
    # Fixed public engineering fixture, not hidden data or a learned model.
    labels = [[k, i % 2] for i, k in enumerate(ids)]
    predictions = [[k, .5] for k in ids]
    protocol_id = "rehearsal-" + ceremony
    protocol = {"protocol_id": protocol_id, "protocol_digest": fingerprint(VERSION),
                "split_digest": fingerprint(ids), "dataset_digest": fingerprint(labels),
                "test_ids": ids, "epsilon": .01,
                "disclosure_policy_digest": fingerprint({"synthetic": True, "decimals": 2}),
                "release_decimals": 2}
    ledger = Ledger(db)
    view = ledger.register({"protocol": protocol, "outcomes": labels})
    req = {"protocol_id": protocol_id, "view_digest": fingerprint(view),
           "candidate_digest": fingerprint(predictions), "model_digest": fingerprint("constant-half"),
           "code_digest": code_fingerprint(), "config_digest": fingerprint({"p": .5}),
           "predictions": predictions}
    receipt = ledger.freeze(req)
    release = {"protocol_id": protocol_id, "freeze_digest": receipt["freeze_digest"],
               "release_approval_digest": fingerprint("SYNTHETIC_ONLY_NOT_EXTERNAL_APPROVAL")}
    report = ledger.release(release)
    path = directory / ("ape-synthetic-retry-" + ceremony + ".json")
    with path.open("x", encoding="utf-8") as f:
        f.write(canonical_json(release))
    # Reopen persisted state in a different process, not a second evaluation.
    proc = subprocess.run([sys.executable, "-m", "ape.custody", "--db", str(db),
                           "release", "--input", str(path)], cwd=ROOT,
                          capture_output=True, text=True, timeout=30)
    retry_ok = (proc.returncode == 0 and not proc.stderr
                and json.loads(proc.stdout) == report)
    rejected = False
    try:
        Ledger(db).freeze({**req, "candidate_digest": fingerprint("changed")})
    except CustodyError:
        rejected = True
    with closing(sqlite3.connect(db)) as c:
        releases = c.execute("SELECT count(*) FROM audit WHERE status='released'").fetchone()[0]
    ok = retry_ok and rejected and releases == 1
    return _evidence("validator_rehearsal", ceremony,
                     status="SYNTHETIC_REHEARSAL_PASS" if ok else "SYNTHETIC_REHEARSAL_FAIL",
                     sentinel_read="ACCESSIBLE", view_digest=fingerprint(view),
                     freeze_digest=receipt["freeze_digest"], report_digest=fingerprint(report),
                     aggregate={"count": report["count"], "brier": report["brier"],
                                "log_loss": report["log_loss"]},
                     restart_retry_identical=retry_ok, changed_freeze_rejected=rejected,
                     release_events=releases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, help="existing absolute synthetic-only directory outside repo")
    parser.add_argument("operation", choices=("prepare", "probe", "rehearse"))
    parser.add_argument("--ceremony-id")
    args = parser.parse_args(argv)
    try:
        if args.operation == "prepare":
            if args.ceremony_id is not None:
                raise ValueError("unexpected ceremony ID")
            evidence = prepare(args.state_dir)
        else:
            if not args.ceremony_id:
                raise ValueError("ceremony ID required")
            evidence = {"probe": probe, "rehearse": rehearse}[args.operation](args.state_dir, args.ceremony_id)
        print(canonical_json(evidence))
        return 0 if evidence["status"] in ("SENTINEL_CREATED", "DENIAL_OBSERVED_NOT_ATTESTED",
                                           "SYNTHETIC_REHEARSAL_PASS") else 2
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
        print("synthetic ceremony operation rejected; inspect privately", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
