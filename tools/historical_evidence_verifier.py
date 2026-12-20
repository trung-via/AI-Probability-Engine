"""Read-only R7 intake for archived synthetic R6 evidence; never a trust decision."""
import argparse
import os
from pathlib import Path
import stat
import subprocess
import sys

from ape.core import canonical_json
from tools import external_timestamp_pilot as r6
from tools.timestamp_ceremony import MAX_DER, _bytes, _sha

VERSION = "ape-g04-r7-evidence-intake-v1"
_REQUIRED = {
    "manifest.json": r6.MANIFEST_LIMIT,
    "request.tsq": MAX_DER,
    "response.tsr": MAX_DER,
    "cacert.pem": MAX_DER,
    "tsa.crt": MAX_DER,
}
_OPTIONAL = {
    "root_ca.crl": MAX_DER,
    "ocsp_request.der": MAX_DER,
    "ocsp_response.der": MAX_DER,
    "archive_receipt.bin": MAX_DER,
}
_REPARSE_POINT = 0x400


def _linked(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT))


def _read_fixed(path, limit, *, optional=False):
    """Reject non-regular entries and ordinary substitution during a bounded read."""
    try:
        before = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (_linked(before) or not stat.S_ISREG(before.st_mode)
            or not 0 < before.st_size <= limit):
        raise ValueError("artifact rejected")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (_linked(opened) or not stat.S_ISREG(opened.st_mode)
                or not os.path.samestat(before, opened)):
            raise ValueError("artifact changed")
        raw = _bytes(stream.read(limit + 1), limit)
        after = os.fstat(stream.fileno())
    current = path.lstat()
    # Windows path and descriptor stat calls can report different timestamp
    # metadata for the same file. Compare each interface with itself, but check
    # identity and exact byte count across all observations.
    if (any(_linked(x) or not stat.S_ISREG(x.st_mode)
            or not os.path.samestat(opened, x) or x.st_size != len(raw)
            for x in (before, opened, after, current))
            or (before.st_mtime_ns, before.st_ctime_ns)
            != (current.st_mtime_ns, current.st_ctime_ns)
            or (opened.st_mtime_ns, opened.st_ctime_ns)
            != (after.st_mtime_ns, after.st_ctime_ns)):
        raise ValueError("artifact changed")
    return raw


def inspect_archive(directory):
    """Recheck original bytes using the pinned R6 provider and report R7 HOLD.

    The directory must be a stable, private, local copy under the operator's
    control. This function is not an adversarial filesystem isolation boundary.
    Only fixed filenames are opened. No trust settings can be supplied by files.
    """
    path = Path(directory)
    info = path.lstat()
    if _linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("archive directory rejected")
    blobs = {name: _read_fixed(path / name, limit) for name, limit in _REQUIRED.items()}
    for name, limit in _OPTIONAL.items():
        raw = _read_fixed(path / name, limit, optional=True)
        if raw is not None:
            blobs[name] = raw
    checked = r6._verify(
        blobs["manifest.json"], blobs["request.tsq"], blobs["response.tsr"],
        blobs["cacert.pem"], blobs["tsa.crt"], blobs.get("root_ca.crl"),
        profile=r6._FREETSA,
    )
    if (checked["status"] != r6.CHECKED or checked["provider_profile"] != "published-candidate"
            or any(checked[key] is not False for key in (
                "external_trust_verified", "revocation_verified", "ocsp_verified"
            ))):
        raise ValueError("unexpected R6 result")
    ocsp_present = "ocsp_response.der" in blobs or "ocsp_request.der" in blobs
    archive_present = "archive_receipt.bin" in blobs
    return {
        "version": VERSION,
        "decision": "HOLD_HISTORICAL_EVIDENCE",
        "reason_codes": [
            "OCSP_ARTIFACT_UNASSESSED" if ocsp_present else "OCSP_ARTIFACT_ABSENT",
            "ARCHIVE_ARTIFACT_UNASSESSED" if archive_present else "ARCHIVE_ARTIFACT_ABSENT",
            "INDEPENDENT_HISTORICAL_ASSESSMENT_REQUIRED",
        ],
        "gate": r6.GATE,
        "external_trust_verified": False,
        "signature": "R6_PINNED_SIGNATURE_AND_REQUEST_VERIFIED",
        "status_at_gen_time": "UNVERIFIED",
        "independent_archive": "UNVERIFIED",
        "crl_signature_coverage_checked": checked["crl_signature_coverage_checked"],
        "signed_gen_time": checked["gen_time"],
        "artifacts": {name: {"sha256": _sha(raw), "size_bytes": len(raw)}
                      for name, raw in blobs.items()},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    args = parser.parse_args(argv)
    try:
        report = inspect_archive(args.directory)
    except (KeyError, ValueError, TypeError, UnicodeError, OSError, OverflowError,
            RecursionError, subprocess.TimeoutExpired):
        print("R7_EVIDENCE_INTAKE_REJECTED", file=sys.stderr)
        return 2
    print(canonical_json(report))
    return 1  # Explicit HOLD; success must not be inferred from a zero exit.


if __name__ == "__main__":
    raise SystemExit(main())
