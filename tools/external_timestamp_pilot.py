"""Offline-only synthetic timestamp pilot. No networking or external trust promotion."""
import argparse
import datetime as dt
from pathlib import Path, PureWindowsPath
import re
import secrets
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from ape.core import canonical_json, parse_json
from tools.timestamp_ceremony import (
    GATE, _Lab, _accuracy, _bytes, _line, _nonce, _read, _sha, _time, _utc,
)

VERSION = "ape-g04-r6-synthetic-canary"
PREPARED = "SYNTHETIC_EXTERNAL_TSA_REQUEST_PREPARED"
CHECKED = "SYNTHETIC_EXTERNAL_TSA_SIGNATURE_CHECKED"
WINDOW_SECONDS = 1800
CLOCK_MARGIN_MS = 1000
MANIFEST_LIMIT = 4096


@dataclass(frozen=True)
class _Profile:
    policy: str
    root_bytes: str
    signer_bytes: str
    root_der: str
    signer_der: str
    accuracy_us: int = 500000


# Published by provider, not independently audited. Rotation requires a reviewed update.
_FREETSA = _Profile(
    "1.2.3.4.1",
    "2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438",
    "8bfb0305bb64e2571ca507552ef3245cb1c2fee8728e0ff8689225081ea13467",
    "a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc",
    "32e841a95cc1164101ffde41298ef2fc75c1c4372ef095e88a6bbd47dfb191fc",
)


def _iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _manifest(raw):
    obj = parse_json(_bytes(raw, MANIFEST_LIMIT).decode("utf-8"))
    if not isinstance(obj, dict) or set(obj) != {
        "version", "synthetic_only", "provider", "canary", "issued_at", "expires_at"
    }:
        raise ValueError("invalid canary manifest")
    if (obj["version"] != VERSION or obj["synthetic_only"] is not True or
            obj["provider"] != "FreeTSA-published-candidate" or
            type(obj["canary"]) is not str or
            not re.fullmatch("[0-9a-f]{64}", obj["canary"])):
        raise ValueError("invalid synthetic canary")
    issue, end = _utc(obj["issued_at"]), _utc(obj["expires_at"])
    if end - issue != dt.timedelta(seconds=WINDOW_SECONDS):
        raise ValueError("invalid time window")
    return obj, _sha(canonical_json(obj).encode("utf-8")), issue, end


def _policy(text, profile):
    if (_line(text, "Version") != "1" or _line(text, "Hash Algorithm") != "sha256" or
            _line(text, "Policy OID") != profile.policy):
        raise ValueError("unexpected timestamp algorithm, policy or version")


def _create_request(commitment, profile):
    with tempfile.TemporaryDirectory(prefix="ape-ext-ts-") as directory:
        lab = _Lab(directory)
        out = lab.directory / "request.tsq"
        lab.ts("-query", "-digest", commitment, "-sha256", "-cert", "-tspolicy",
               profile.policy, "-out", str(out))
        text = lab.ts("-query", "-in", str(out), "-text")
        _policy(text, profile)
        _nonce(text)
        if _line(text, "Certificate required") != "yes":
            raise ValueError("signer certificate request required")
        return _read(out)


def prepare(directory):
    """Generate a fresh canary only; no caller data, no overwrite and no networking."""
    path = Path(directory)
    path.mkdir(mode=0o700, parents=False, exist_ok=False)
    issue = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    manifest = {"version": VERSION, "synthetic_only": True,
                "provider": "FreeTSA-published-candidate", "canary": secrets.token_hex(32),
                "issued_at": _iso(issue),
                "expires_at": _iso(issue + dt.timedelta(seconds=WINDOW_SECONDS))}
    raw = canonical_json(manifest).encode("utf-8")
    # Keep failed attempts visible: do not remove partially written directory.
    with (path / "manifest.json").open("xb") as handle:
        handle.write(raw)
    _, commitment, _, _ = _manifest(raw)
    query = _create_request(commitment, _FREETSA)
    with (path / "request.tsq").open("xb") as handle:
        handle.write(query)
    return {"version": VERSION, "status": PREPARED, "synthetic_only": True,
            "external_trust_verified": False, "gate": GATE,
            "request_sha256": _sha(query), "commitment": commitment}


def _pinned_cert(lab, name, raw, raw_pin, der_pin):
    if (_sha(_bytes(raw)) != raw_pin or
            not re.fullmatch(rb"-----BEGIN CERTIFICATE-----\r?\n"
                             rb"(?:[A-Za-z0-9+/=]+\r?\n)+"
                             rb"-----END CERTIFICATE-----\r?\n?", raw)):
        raise ValueError("certificate raw pin mismatch")
    path = lab.snapshot(name + ".pem", raw)
    der = lab.directory / (name + ".der")
    lab.run(["x509", "-in", path, "-outform", "DER", "-out", str(der)])
    if _sha(_read(der)) != der_pin:
        raise ValueError("certificate DER pin mismatch")
    return path


def _empty_ca_store_location(path):
    # Some Windows OpenSSL builds parse file:///C:/... as the nonexistent
    # /C:/...; a native directory path selects the same empty trust store.
    return str(path) if isinstance(path, PureWindowsPath) else path.as_uri()


def _verify(raw_manifest, request, response, root_pem, signer_pem, crl_raw, *, profile):
    """Internal testable checker. CLI cannot substitute a provider profile or pin."""
    _, commitment, issue, end = _manifest(raw_manifest)
    with tempfile.TemporaryDirectory(prefix="ape-ext-ts-") as directory:
        lab = _Lab(directory)
        root = _pinned_cert(lab, "root", root_pem, profile.root_bytes, profile.root_der)
        signer = _pinned_cert(lab, "signer", signer_pem, profile.signer_bytes, profile.signer_der)
        query = lab.snapshot("request.tsq", request)
        reply = lab.snapshot("response.tsr", response)
        lab.der("query", query, request)
        lab.der("reply", reply, response)
        qtext = lab.ts("-query", "-in", query, "-text")
        _policy(qtext, profile)
        nonce = _nonce(qtext)
        if _line(qtext, "Certificate required") != "yes":
            raise ValueError("certificate request required")
        trust = ["-CAfile", root, "-CApath", str(lab.empty),
                 "-CAstore", _empty_ca_store_location(lab.empty), "-untrusted", signer]
        for binding in (["-queryfile", query], ["-digest", commitment]):
            if lab.ts("-verify", "-in", reply, *binding, *trust) != "Verification: OK":
                raise ValueError("timestamp verification failed")
        # CMS must authenticate using *only* the pinned signer, not an arbitrary
        # certificate signed by the same CA. The independent ts checks above
        # perform ESS/nonce/imprint and chain validation.
        token = lab.directory / "token.der"
        lab.ts("-reply", "-in", reply, "-token_out", "-out", str(token))
        _read(token)
        content = lab.directory / "tstinfo.der"
        lab.run(["cms", "-verify", "-inform", "DER", "-in", str(token),
                 "-binary", "-noverify", "-nointern", "-certfile", signer,
                 "-out", str(content)])
        _read(content)
        text = lab.ts("-reply", "-in", reply, "-text")
        if text.count("\nTST info:\n") != 1:
            raise ValueError("unexpected timestamp response")
        status, signed = text.split("\nTST info:\n")
        if _line(status, "Status") != "Granted.":
            raise ValueError("timestamp response not granted")
        _policy(signed, profile)
        if _nonce(signed) != nonce:
            raise ValueError("nonce mismatch")
        stamp, accuracy_us = _time(signed), _accuracy(signed)
        if accuracy_us != profile.accuracy_us:
            raise ValueError("provider signed accuracy differs from published policy")
        # The published provider truncates sub-millisecond digits. Reject
        # non-millisecond timestamps rather than choosing an undocumented rule.
        if stamp.microsecond % 1000:
            raise ValueError("unexpected timestamp resolution")
        # Check chain validity both at verify time (above) and signed time.
        if lab.ts("-verify", "-in", reply, "-queryfile", query, *trust,
                  "-attime", str(int(stamp.timestamp()))) != "Verification: OK":
            raise ValueError("signer chain invalid at signed time")
        margin = dt.timedelta(microseconds=accuracy_us, milliseconds=CLOCK_MARGIN_MS + 1)
        if (not issue < stamp - margin or not stamp + margin < end or
                stamp - margin > dt.datetime.now(dt.timezone.utc)):
            raise ValueError("timestamp accuracy interval outside canary window")
        # Optional CRL evidence only. It is not equivalent to fresh OCSP or
        # independent assessment of provider revocation and operational trust.
        crl_checked = False
        if crl_raw is not None:
            raw_crl = _bytes(crl_raw)
            src = lab.snapshot("provided.crl", raw_crl)
            crl_pem = lab.directory / "crl.pem"
            form = "PEM" if raw_crl.startswith(b"-----BEGIN X509 CRL-----") else "DER"
            lab.run(["crl", "-inform", form, "-in", src, "-out", str(crl_pem)])
            _read(crl_pem)
            check = ["verify", "-CAfile", root, "-no-CApath", "-no-CAstore",
                     "-crl_check", "-CRLfile", str(crl_pem), "-purpose", "timestampsign"]
            # OpenSSL validates signature, issuer coverage, dates, and revocation
            # at both times. A current CRL issued after genTime may fail closed.
            lab.run([*check, signer])
            lab.run([*check, "-attime", str(int(stamp.timestamp())), signer])
            crl_checked = True
        return {
            "version": VERSION, "status": CHECKED, "synthetic_only": True,
            "gate": GATE, "external_trust_verified": False,
            "revocation_verified": False, "ocsp_verified": False,
            "crl_signature_coverage_checked": crl_checked,
            "commitment": commitment, "policy_oid": profile.policy,
            "gen_time": stamp.isoformat().replace("+00:00", "Z"),
            "signed_accuracy_us": accuracy_us,
            "fixed_clock_margin_ms": CLOCK_MARGIN_MS,
            "truncation_allowance_ms": 1,
            "request_sha256": _sha(request), "response_sha256": _sha(response),
            "root_pem_sha256": _sha(root_pem), "signer_pem_sha256": _sha(signer_pem),
            "crl_sha256": _sha(crl_raw) if crl_raw is not None else None,
            "openssl_version": lab.version,
            "provider_profile": "published-candidate" if profile is _FREETSA else "internal-test-only",
        }


def verify(directory):
    path = Path(directory)
    crl = path / "root_ca.crl"
    return _verify(
        _read(path / "manifest.json", MANIFEST_LIMIT), _read(path / "request.tsq"),
        _read(path / "response.tsr"), _read(path / "cacert.pem"),
        _read(path / "tsa.crt"), _read(crl) if crl.exists() else None, profile=_FREETSA,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "verify"):
        commands.add_parser(name).add_argument("--directory", required=True)
    args = parser.parse_args(argv)
    try:
        result = prepare(args.directory) if args.command == "prepare" else verify(args.directory)
        print(canonical_json(result))
        return 0
    except (ValueError, TypeError, UnicodeError, OSError, OverflowError,
            RecursionError, subprocess.TimeoutExpired):
        print("synthetic external timestamp pilot rejected", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
