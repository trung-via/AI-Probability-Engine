"""Offline RFC 3161 laboratory signature rehearsal; never an external attestation."""
import argparse
import datetime as dt
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile

from ape.core import canonical_json
from tools.prospective_ceremony import GATE, _frozen, _load, _utc

VERSION = "ape-g04-r5-synthetic"
STATUS = "SYNTHETIC_RFC3161_SIGNATURE_VERIFIED"
LAB_POLICY = "1.3.6.1.4.1.32473.1"
MAX_DER = 2 * 1024 * 1024
MAX_TEXT = 256 * 1024
TIMEOUT = 15
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _empty_ca_store_location(path):
    # Windows OpenSSL may read file:///C:/... as /C:/.... The native
    # directory path selects the same freshly isolated empty store.
    return str(path) if isinstance(path, PureWindowsPath) else path.as_uri()


def _bytes(raw, limit=MAX_DER):
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise ValueError("invalid artifact size")
    return raw


def _read(path, limit=MAX_DER):
    with Path(path).open("rb") as handle:
        return _bytes(handle.read(limit + 1), limit)


def _line(text, key):
    values = re.findall(r"^" + re.escape(key) + r": ([^\r\n]*)$", text, re.M)
    if len(values) != 1:
        raise ValueError("missing or ambiguous timestamp field")
    return values[0]


def _nonce(text):
    nonce = _line(text, "Nonce")
    if not re.fullmatch(r"0x[0-9a-fA-F]{1,64}", nonce) or int(nonce, 16) == 0:
        raise ValueError("nonzero nonce required")
    return int(nonce, 16)


def _policy(text):
    if (_line(text, "Hash Algorithm") != "sha256" or
            _line(text, "Policy OID") != LAB_POLICY or _line(text, "Version") != "1"):
        raise ValueError("unexpected timestamp algorithm, policy or version")


def _time(text):
    # OpenSSL ts -reply -text prints GMT using English month names.
    value = _line(text, "Time stamp")
    m = re.fullmatch(r"([A-Z][a-z]{2}) +([0-9]{1,2}) ([0-9]{2}):([0-9]{2}):"
                     r"([0-9]{2})(?:\.([0-9]{1,6}))? ([0-9]{4}) GMT", value)
    if not m or m[1] not in MONTHS:
        raise ValueError("unsupported timestamp format")
    return dt.datetime(int(m[7]), MONTHS.index(m[1]) + 1, int(m[2]),
                       int(m[3]), int(m[4]), int(m[5]), int((m[6] or "").ljust(6, "0")),
                       tzinfo=dt.timezone.utc)


def _accuracy(text):
    value = _line(text, "Accuracy")
    m = re.fullmatch(r"(0x[0-9A-Fa-f]+|unspecified) seconds, "
                     r"(0x[0-9A-Fa-f]+|unspecified) millis, "
                     r"(0x[0-9A-Fa-f]+|unspecified) micros", value)
    if not m:
        raise ValueError("signed accuracy required")
    if any(len(part) > 12 for part in m.groups() if part != "unspecified"):
        raise ValueError("invalid accuracy")
    seconds, millis, micros = (0 if part == "unspecified" else int(part, 16)
                               for part in m.groups())
    total = seconds * 1_000_000 + millis * 1_000 + micros
    if ((m[2] != "unspecified" and not 1 <= millis <= 999) or
            (m[3] != "unspecified" and not 1 <= micros <= 999) or
            not 0 < total <= 60_000_000):
        raise ValueError("invalid or excessive signed accuracy")
    return total


class _Lab:
    """Snapshot artifacts into a private temporary directory and invoke OpenSSL."""
    def __init__(self, directory):
        self.directory = Path(directory)
        selected = shutil.which("openssl")
        if not selected:
            raise ValueError("OpenSSL 3.x required")
        self.exe = str(Path(selected).resolve())
        self.config = self.directory / "empty.cnf"
        self.config.write_text("", encoding="ascii")
        self.empty = self.directory / "empty-trust"
        self.empty.mkdir()
        # No inherited OpenSSL/SSL config, module, trust, proxy or locale variables.
        self.env = {"PATH": str(Path(self.exe).parent),
                    "OPENSSL_CONF": str(self.config), "LC_ALL": "C", "LANG": "C"}
        for key in ("SystemRoot", "WINDIR"):
            if key in os.environ:
                self.env[key] = os.environ[key]
        self.version = self.run(["version"])
        if not re.match(r"OpenSSL 3\.[0-9]+\.[0-9]+\b", self.version):
            raise ValueError("OpenSSL 3.x required")

    def run(self, args):
        # Bounded copied DER inputs, bounded readback and per-command timeout.
        # Capture output to disk, not unbounded Python memory. No shell invocation.
        with tempfile.TemporaryFile(dir=self.directory) as stdout, \
                tempfile.TemporaryFile(dir=self.directory) as stderr:
            result = subprocess.run([self.exe, *args], cwd=self.directory, env=self.env,
                                    stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                    timeout=TIMEOUT, check=False)
            stdout.seek(0)
            raw = stdout.read(MAX_TEXT + 1)
            if result.returncode != 0 or len(raw) > MAX_TEXT:
                raise ValueError("OpenSSL operation rejected")
            return raw.decode("utf-8", errors="strict").replace("\r\n", "\n").strip()

    def ts(self, *args):
        return self.run(["ts", "-config", str(self.config), *args])

    def snapshot(self, name, raw):
        path = self.directory / name
        path.write_bytes(_bytes(raw))
        return str(path)

    def der(self, mode, source, raw):
        # Reject trailing data and non-canonical encodings, not only decoded prefix.
        out = self.directory / (mode + ".canonical")
        self.ts("-" + mode, "-in", source, "-out", str(out))
        if _read(out) != raw:
            raise ValueError("noncanonical timestamp artifact")


def create_request(frozen):
    """Return DER request for the exact recomputed semantic SHA-256 commitment."""
    commitment = _frozen(frozen)["commitment"]
    with tempfile.TemporaryDirectory(prefix="ape-ts-") as directory:
        lab = _Lab(directory)
        out = lab.directory / "request.tsq"
        lab.ts("-query", "-digest", commitment, "-sha256", "-cert", "-tspolicy",
               LAB_POLICY, "-out", str(out))
        raw = _read(out)
        text = lab.ts("-query", "-in", str(out), "-text")
        _policy(text)
        _nonce(text)
        if _line(text, "Certificate required") != "yes":
            raise ValueError("signer certificate request required")
        return raw


def verify(frozen, request, response, root_pem, *, expected_root_sha256,
           clock_uncertainty_ms):
    """Verify synthetic signature/binding and conservative time window, never external trust."""
    frozen = _frozen(frozen)
    if (type(expected_root_sha256) is not str or
            not re.fullmatch(r"[0-9a-f]{64}", expected_root_sha256) or
            _sha(_bytes(root_pem)) != expected_root_sha256):
        raise ValueError("lab trust root pin mismatch")
    # Accept one plain PEM certificate only; no hidden extra CA certificates or keys.
    if not re.fullmatch(rb"-----BEGIN CERTIFICATE-----\r?\n"
                        rb"(?:[A-Za-z0-9+/=]+\r?\n)+"
                        rb"-----END CERTIFICATE-----\r?\n?", root_pem):
        raise ValueError("single PEM trust root required")
    if type(clock_uncertainty_ms) is not int or not 1000 <= clock_uncertainty_ms <= 60000:
        raise ValueError("explicit lab clock uncertainty of 1000..60000ms required")
    with tempfile.TemporaryDirectory(prefix="ape-ts-") as directory:
        lab = _Lab(directory)
        query = lab.snapshot("request.tsq", request)
        token = lab.snapshot("response.tsr", response)
        root = lab.snapshot("root.pem", root_pem)
        lab.der("query", query, request)
        lab.der("reply", token, response)
        qtext = lab.ts("-query", "-in", query, "-text")
        _policy(qtext)
        nonce = _nonce(qtext)
        if _line(qtext, "Certificate required") != "yes":
            raise ValueError("signer certificate request required")
        trust = ["-CAfile", root, "-CApath", str(lab.empty), "-CAstore", _empty_ca_store_location(lab.empty)]
        # Query verification checks nonce/policy/imprint/signature; separately bind
        # the verified token to the recomputed commitment, even if request was swapped.
        for binding in (["-queryfile", query], ["-digest", frozen["commitment"]]):
            if lab.ts("-verify", "-in", token, *binding, *trust) != "Verification: OK":
                raise ValueError("timestamp verification failed")
        text = lab.ts("-reply", "-in", token, "-text")
        # Extract only signed TST info from the already verified response snapshot.
        if text.count("\nTST info:\n") != 1:
            raise ValueError("unexpected timestamp response")
        status, signed = text.split("\nTST info:\n")
        if _line(status, "Status") != "Granted.":
            raise ValueError("timestamp response not granted")
        _policy(signed)
        if _nonce(signed) != nonce:
            raise ValueError("nonce mismatch")
        stamp = _time(signed)
        accuracy_us = _accuracy(signed)
        # The initial check uses current-time chain validation; also verify at the
        # signed genTime. This does not establish revocation or historical trust.
        if lab.ts("-verify", "-in", token, "-queryfile", query, *trust,
                  "-attime", str(int(stamp.timestamp()))) != "Verification: OK":
            raise ValueError("signer chain invalid at signed time")
        margin = dt.timedelta(microseconds=accuracy_us, milliseconds=clock_uncertainty_ms)
        manifest = frozen["manifest"]
        if not (_utc(manifest["issued_at"]) < stamp - margin and stamp + margin <
                min(_utc(row["target_start"]) for row in manifest["rows"])):
            raise ValueError("timestamp uncertainty interval outside strict forecast window")
        return {"version": VERSION, "status": STATUS, "synthetic_only": True, "gate": GATE,
                "external_trust_verified": False, "revocation_verified": False,
                "commitment": frozen["commitment"], "policy_oid": LAB_POLICY,
                "gen_time": stamp.isoformat().replace("+00:00", "Z"),
                "signed_accuracy_us": accuracy_us, "assumed_lab_clock_uncertainty_ms": clock_uncertainty_ms,
                "request_sha256": _sha(request), "response_sha256": _sha(response),
                "root_pem_sha256": expected_root_sha256, "openssl_version": lab.version}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    request = commands.add_parser("request")
    request.add_argument("--frozen", required=True)
    request.add_argument("--output", required=True)
    check = commands.add_parser("verify")
    for key in ("frozen", "request", "response", "root-pem", "expected-root-sha256"):
        check.add_argument("--" + key, required=True)
    check.add_argument("--clock-uncertainty-ms", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        frozen = _load(args.frozen)
        if args.command == "request":
            raw = create_request(frozen)
            # No overwriting preexisting request or arbitrary existing file.
            with Path(args.output).open("xb") as handle:
                handle.write(raw)
            result = {"version": VERSION, "synthetic_only": True, "gate": GATE,
                      "status": "SYNTHETIC_RFC3161_REQUEST_CREATED", "request_sha256": _sha(raw)}
        else:
            result = verify(frozen, _read(args.request), _read(args.response), _read(args.root_pem),
                            expected_root_sha256=args.expected_root_sha256,
                            clock_uncertainty_ms=args.clock_uncertainty_ms)
        print(canonical_json(result))
        return 0
    except (ValueError, TypeError, UnicodeError, OSError, OverflowError,
            RecursionError, subprocess.TimeoutExpired):
        print("synthetic timestamp request rejected", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
