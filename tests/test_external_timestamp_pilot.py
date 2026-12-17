import datetime as dt
import hashlib
import json
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ape.core import canonical_json
from tools import external_timestamp_pilot as ep


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canary(issue, value="a" * 64):
    return canonical_json({
        "version": ep.VERSION, "synthetic_only": True,
        "provider": "FreeTSA-published-candidate", "canary": value,
        "issued_at": ep._iso(issue),
        "expires_at": ep._iso(issue + dt.timedelta(seconds=ep.WINDOW_SECONDS)),
    }).encode("utf-8")


class ExternalContractTests(unittest.TestCase):
    def test_empty_ca_store_location_preserves_isolated_directory(self):
        windows = PureWindowsPath(r"C:\APE test\empty")
        self.assertEqual(ep._empty_ca_store_location(windows), str(windows))
        if sys.platform != "win32":
            self.assertEqual(
                ep._empty_ca_store_location(Path("/tmp/APE test/empty")),
                "file:///tmp/APE%20test/empty",
            )

    def test_manifest_strict(self):
        issue = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        raw = canary(issue)
        obj, commitment, start, end = ep._manifest(raw)
        self.assertEqual(commitment, digest(raw))
        self.assertEqual(end - start, dt.timedelta(seconds=ep.WINDOW_SECONDS))
        for bad in ({**obj, "synthetic_only": False}, {**obj, "canary": "a"},
                    {**obj, "rows": []}, {**obj, "expires_at": obj["issued_at"]},
                    {**obj, "provider": "other"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ep._manifest(canonical_json(bad).encode("utf-8"))

    def test_cli_no_profile_or_pin_override(self):
        cmd = [sys.executable, "-m", "tools.external_timestamp_pilot",
               "verify", "--directory", "absent"]
        result = subprocess.run(cmd + ["--root-sha256", "a" * 64], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b'"status"', result.stdout)

    def test_missing_openssl_fails_closed_and_preserves_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "new"
            with patch("tools.timestamp_ceremony.shutil.which", return_value=None):
                with self.assertRaises(ValueError):
                    ep.prepare(target)
            self.assertTrue((target / "manifest.json").is_file())
            self.assertFalse((target / "request.tsq").exists())
            with self.assertRaises(FileExistsError):
                ep.prepare(target)


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL unavailable: no cryptographic evidence")
class ExternalCryptoTests(unittest.TestCase):
    @classmethod
    def ssl(cls, *args):
        return subprocess.run([shutil.which("openssl"), *args], cwd=cls.base,
                              capture_output=True, check=True, timeout=15)

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="ape-external-fixture-")
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.ssl("req", "-new", "-x509", "-days", "2", "-newkey", "rsa:2048", "-nodes",
                "-keyout", "root.key", "-out", "root.pem", "-subj", "/CN=APE-ROOT",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        (cls.base / "ext.cnf").write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=critical,timeStamping\nsubjectKeyIdentifier=hash\n"
            "authorityKeyIdentifier=keyid,issuer\n", encoding="ascii")
        for name in ("tsa", "other"):
            cls.ssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:secp384r1",
                    "-nodes", "-keyout", name + ".key", "-out", name + ".csr",
                    "-subj", "/CN=APE-" + name)
            cls.ssl("x509", "-req", "-days", "1", "-in", name + ".csr", "-CA", "root.pem",
                    "-CAkey", "root.key", "-CAcreateserial", "-out", name + ".pem",
                    "-extfile", "ext.cnf")
        (cls.base / "serial").write_text("01\n", encoding="ascii")
        cls.config = """[tsa]
default_tsa=lab
[lab]
serial=serial
signer_digest=sha512
signer_cert=tsa.pem
certs=root.pem
signer_key=tsa.key
default_policy=1.3.6.1.4.1.32473.6
other_policies=1.3.6.1.4.1.32473.7
digests=sha256,sha3-256
accuracy=millisecs:500
clock_precision_digits=3
ordering=no
tsa_name=yes
ess_cert_id_chain=no
ess_cert_id_alg=sha256
"""
        cls.root = (cls.base / "root.pem").read_bytes()
        cls.signer = (cls.base / "tsa.pem").read_bytes()
        cls.profile = ep._Profile(
            "1.3.6.1.4.1.32473.6", digest(cls.root), digest(cls.signer),
            digest(cls.ssl("x509", "-in", "root.pem", "-outform", "DER").stdout),
            digest(cls.ssl("x509", "-in", "tsa.pem", "-outform", "DER").stdout),
        )
        (cls.base / "index.txt").write_text("", encoding="ascii")
        (cls.base / "ca-serial").write_text("10\n", encoding="ascii")
        (cls.base / "newcerts").mkdir()
        (cls.base / "ca.cnf").write_text("""[ca]
default_ca=lab
[lab]
database=index.txt
serial=ca-serial
new_certs_dir=newcerts
certificate=root.pem
private_key=root.key
default_md=sha256
default_crl_days=1
policy=policy
[policy]
commonName=supplied
""", encoding="ascii")
        cls.ssl("ca", "-config", "ca.cnf", "-gencrl", "-out", "good.crl")
        cls.crl = (cls.base / "good.crl").read_bytes()

    def setUp(self):
        self.raw = canary(dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
                          - dt.timedelta(seconds=20))
        self.query = ep._create_request(ep._manifest(self.raw)[1], self.profile)
        self.response = self.sign(self.query)

    def sign(self, query, config=None):
        (self.base / "query.tsq").write_bytes(query)
        (self.base / "tsa.cnf").write_text(config if config is not None else self.config,
                                           encoding="ascii")
        self.ssl("ts", "-reply", "-config", "tsa.cnf", "-queryfile", "query.tsq",
                 "-out", "reply.tsr")
        return (self.base / "reply.tsr").read_bytes()

    def check(self, **kwargs):
        args = {"raw_manifest": self.raw, "request": self.query, "response": self.response,
                "root_pem": self.root, "signer_pem": self.signer, "crl_raw": None,
                "profile": self.profile}
        return ep._verify(**{**args, **kwargs})

    def test_real_signature_checked_without_promotion(self):
        r = self.check()
        self.assertEqual(r["status"], ep.CHECKED)
        self.assertEqual(r["provider_profile"], "internal-test-only")
        self.assertEqual(r["signed_accuracy_us"], 500000)
        self.assertFalse(r["external_trust_verified"])
        self.assertFalse(r["revocation_verified"])
        self.assertFalse(r["crl_signature_coverage_checked"])
        self.assertEqual(r["gate"], ep.GATE)

    def test_good_crl_evidence_is_not_ocsp(self):
        r = self.check(crl_raw=self.crl)
        self.assertTrue(r["crl_signature_coverage_checked"])
        self.assertFalse(r["ocsp_verified"])
        self.assertFalse(r["revocation_verified"])

    def test_bad_crl_rejected(self):
        for bad in (b"malformed", self.crl[:-30]):
            with self.subTest(bad=bad[:5]), self.assertRaises(ValueError):
                self.check(crl_raw=bad)

    def test_revoked_signer_rejected_by_signed_crl(self):
        self.ssl("ca", "-config", "ca.cnf", "-revoke", "tsa.pem")
        self.ssl("ca", "-config", "ca.cnf", "-gencrl", "-out", "revoked.crl")
        with self.assertRaises(ValueError):
            self.check(crl_raw=(self.base / "revoked.crl").read_bytes())

    def test_same_root_wrong_actual_signer(self):
        # Even if ts verification trusts this alternate signer under the same
        # CA, CMS nointern must reject it because the expected signer is pinned.
        alternate = self.config.replace("signer_cert=tsa.pem", "signer_cert=other.pem") \
                               .replace("signer_key=tsa.key", "signer_key=other.key")
        reply = self.sign(self.query, alternate)
        # Establish that TS alone verifies under the trusted CA and embedded
        # alternate signer. Our independent pinned CMS signer check rejects it.
        result = self.ssl("ts", "-verify", "-queryfile", "query.tsq", "-in", "reply.tsr",
                          "-CAfile", "root.pem", "-untrusted", "other.pem")
        self.assertIn(b"Verification: OK", result.stdout)
        with self.assertRaises(ValueError):
            self.check(response=reply)

    def test_root_signer_pins_and_public_profile(self):
        for params in ({"root_pem": self.root + self.root},
                       {"signer_pem": self.root}, {"profile": ep._FREETSA}):
            with self.subTest(params=list(params)), self.assertRaises(ValueError):
                self.check(**params)

    def test_tampered_response_and_query(self):
        tampered = bytearray(self.response)
        tampered[-20] ^= 1
        for params in ({"response": bytes(tampered)}, {"response": self.response + b"x"},
                       {"request": self.query + b"x"}):
            with self.subTest(params=list(params)), self.assertRaises(ValueError):
                self.check(**params)

    def test_alternate_nonce_and_manifest(self):
        alternate = ep._create_request(ep._manifest(self.raw)[1], self.profile)
        with self.assertRaises(ValueError):
            self.check(request=alternate)
        changed = canary(dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
                          - dt.timedelta(seconds=20), value="b" * 64)
        changed_query = ep._create_request(ep._manifest(changed)[1], self.profile)
        with self.assertRaises(ValueError):
            self.check(request=changed_query, response=self.sign(changed_query))

    def test_wrong_accuracy_policy_and_timing(self):
        with self.assertRaises(ValueError):
            self.check(response=self.sign(self.query, self.config.replace("millisecs:500", "millisecs:100")))
        # Deterministic guard test, not dependent on scheduling/clock precision.
        # A signed fixture can occasionally have exactly millisecond resolution
        # even if the lab uses six-digit precision.
        impossible_resolution = dt.datetime.now(dt.timezone.utc).replace(microsecond=123456)
        with patch.object(ep, "_time", return_value=impossible_resolution), self.assertRaises(ValueError):
            self.check()
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        for issue in (now + dt.timedelta(minutes=1), now - dt.timedelta(hours=2)):
            raw = canary(issue)
            query = ep._create_request(ep._manifest(raw)[1], self.profile)
            with self.assertRaises(ValueError):
                self.check(raw_manifest=raw, request=query, response=self.sign(query))

    def test_prepare_is_unique_and_non_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "first"
            self.assertEqual(ep.prepare(target)["status"], ep.PREPARED)
            first = (target / "manifest.json").read_bytes()
            with self.assertRaises(FileExistsError):
                ep.prepare(target)
            self.assertEqual((target / "manifest.json").read_bytes(), first)
            other = Path(directory) / "second"
            ep.prepare(other)
            self.assertNotEqual(first, (other / "manifest.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
