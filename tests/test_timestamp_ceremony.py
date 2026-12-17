import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import prospective_ceremony as pc
from tools import timestamp_ceremony as tc


def utc(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def synthetic_manifest(issue, start):
    return {
        "version": pc.VERSION, "synthetic_only": True, "batch_id": "offline-lab",
        "cutoff": utc(issue - dt.timedelta(seconds=60)), "issued_at": utc(issue),
        "epsilon": 1e-6, **{key: "a" * 64 for key in pc.DIGEST_FIELDS},
        "rows": [{"target_id": f"t{i:02d}", "target_start": utc(start),
                  "target_end": utc(start + dt.timedelta(minutes=1)),
                  "candidate_p": 0.5, "baseline_p": 0.5} for i in range(20)],
    }


class TimestampContractTests(unittest.TestCase):
    def setUp(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.frozen = pc.freeze(synthetic_manifest(now - dt.timedelta(minutes=2),
                                                    now + dt.timedelta(minutes=2)))

    def test_missing_openssl_fails_closed(self):
        with patch.object(tc.shutil, "which", return_value=None), self.assertRaises(ValueError):
            tc.create_request(self.frozen)

    def test_invalid_manifest_fails_before_openssl(self):
        wrong = copy.deepcopy(self.frozen)
        wrong["manifest"]["synthetic_only"] = False
        with patch.object(tc, "_Lab") as lab, self.assertRaises(ValueError):
            tc.create_request(wrong)
        lab.assert_not_called()

    def test_unsigned_accuracy_rejected(self):
        for val in ("unspecified", "0x0 seconds, unspecified millis, unspecified micros",
                    "0x1 seconds, 0x1000 millis, unspecified micros",
                    "0x100 seconds, unspecified millis, unspecified micros",
                    "0x1 seconds, 0x00 millis, unspecified micros",
                    "0x1 seconds, unspecified millis, 0x00 micros"):
            with self.subTest(val=val), self.assertRaises(ValueError):
                tc._accuracy("Accuracy: " + val)

    def test_fractional_time_is_not_truncated(self):
        self.assertEqual(tc._time("Time stamp: Dec  1 01:02:03.123456 2026 GMT").microsecond,
                         123456)
        for bad in ("Dec  1 01:02:03.1234567 2026 GMT", "Dec  1 01:02:60 2026 GMT",
                    "Dec  1 01:02:03 2026 UTC"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tc._time("Time stamp: " + bad)


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL unavailable: cryptographic fixture not run")
class TimestampCryptoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="ape-lab-fixture-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.path = Path(cls.temp.name)
        cls.run_ssl("req", "-new", "-x509", "-days", "2", "-newkey", "rsa:2048",
                    "-nodes", "-keyout", "root.key", "-out", "root.pem",
                    "-subj", "/CN=APE-SYNTHETIC-ROOT",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        cls.run_ssl("req", "-new", "-x509", "-days", "2", "-newkey", "rsa:2048",
                    "-nodes", "-keyout", "other.key", "-out", "other.pem",
                    "-subj", "/CN=APE-SYNTHETIC-WRONG-ROOT",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        cls.run_ssl("req", "-new", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", "tsa.key", "-out", "tsa.csr", "-subj", "/CN=APE-SYNTHETIC-TSA")
        cls.ext = """basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,timeStamping
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
"""
        (cls.path / "ext.cnf").write_text(cls.ext, encoding="ascii")
        cls.run_ssl("x509", "-req", "-days", "1", "-in", "tsa.csr", "-CA", "root.pem",
                    "-CAkey", "root.key", "-CAcreateserial", "-out", "tsa.pem",
                    "-extfile", "ext.cnf")
        (cls.path / "serial").write_text("01\n", encoding="ascii")
        cls.config = """[tsa]
default_tsa=lab
[lab]
serial=serial
signer_digest=sha256
signer_cert=tsa.pem
certs=root.pem
signer_key=tsa.key
default_policy={policy}
other_policies=1.3.6.1.4.1.32473.2
digests=sha256,sha3-256
accuracy=secs:1,millisecs:2,microsecs:3
clock_precision_digits=6
ordering=yes
tsa_name=yes
ess_cert_id_chain=no
ess_cert_id_alg=sha256
""".format(policy=tc.LAB_POLICY)
        (cls.path / "tsa.cnf").write_text(cls.config, encoding="ascii")
        cls.root = (cls.path / "root.pem").read_bytes()
        cls.pin = hashlib.sha256(cls.root).hexdigest()

    @classmethod
    def run_ssl(cls, *args):
        return subprocess.run([shutil.which("openssl"), *args], cwd=cls.path,
                              check=True, capture_output=True, timeout=15)

    def setUp(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.manifest = synthetic_manifest(now - dt.timedelta(minutes=2),
                                           now + dt.timedelta(minutes=2))
        self.frozen = pc.freeze(self.manifest)
        self.query = tc.create_request(self.frozen)
        self.reply = self.sign(self.query)

    def sign(self, query, config=None):
        (self.path / "query.tsq").write_bytes(query)
        (self.path / "active.cnf").write_text(config if config is not None else self.config,
                                             encoding="ascii")
        self.run_ssl("ts", "-reply", "-config", "active.cnf", "-queryfile", "query.tsq",
                     "-out", "reply.tsr")
        return (self.path / "reply.tsr").read_bytes()

    def check(self, **kwargs):
        inputs = {"frozen": self.frozen, "request": self.query, "response": self.reply,
                  "root_pem": self.root, "expected_root_sha256": self.pin,
                  "clock_uncertainty_ms": 1000}
        return tc.verify(**{**inputs, **kwargs})

    def test_actual_signature_and_complete_binding(self):
        verified = self.check()
        self.assertEqual(verified["status"], tc.STATUS)
        self.assertEqual(verified["gate"], pc.GATE)
        self.assertFalse(verified["external_trust_verified"])
        self.assertFalse(verified["revocation_verified"])
        self.assertEqual(verified["commitment"], self.frozen["commitment"])
        self.assertEqual(verified["signed_accuracy_us"], 1002003)
        self.assertEqual(verified["request_sha256"], hashlib.sha256(self.query).hexdigest())
        self.assertEqual(verified["response_sha256"], hashlib.sha256(self.reply).hexdigest())

    def test_wrong_digest_even_with_matching_signed_query(self):
        other = pc.freeze({**self.manifest, "batch_id": "different"})
        query = tc.create_request(other)
        with self.assertRaises(ValueError):
            self.check(request=query, response=self.sign(query))

    def test_same_digest_wrong_nonce_replay(self):
        another = tc.create_request(self.frozen)
        self.assertNotEqual(another, self.query)
        with self.assertRaises(ValueError):
            self.check(request=another)

    def test_no_nonce_wrong_policy_and_algorithm(self):
        for flags in (["-sha256", "-no_nonce", "-tspolicy", tc.LAB_POLICY],
                      ["-sha256", "-tspolicy", "1.3.6.1.4.1.32473.2"],
                      ["-sha3-256", "-tspolicy", tc.LAB_POLICY]):
            with self.subTest(flags=flags):
                self.run_ssl("ts", "-query", "-digest", self.frozen["commitment"],
                             "-cert", *flags, "-out", "bad.tsq")
                query = (self.path / "bad.tsq").read_bytes()
                with self.assertRaises(ValueError):
                    self.check(request=query, response=self.sign(query))

    def test_wrong_root_and_pin(self):
        other = (self.path / "other.pem").read_bytes()
        for kwargs in ({"expected_root_sha256": "b" * 64},
                       {"root_pem": other, "expected_root_sha256": hashlib.sha256(other).hexdigest()},
                       {"root_pem": self.root + other,
                        "expected_root_sha256": hashlib.sha256(self.root + other).hexdigest()}):
            with self.subTest(kwargs=tuple(kwargs)), self.assertRaises(ValueError):
                self.check(**kwargs)

    def test_wrong_root_even_with_environment_trust(self):
        other = (self.path / "other.pem").read_bytes()
        with patch.dict("os.environ", {"SSL_CERT_FILE": str(self.path / "root.pem"),
                                       "SSL_CERT_DIR": str(self.path),
                                       "OPENSSL_CONF": str(self.path / "nonexistent")}), \
                self.assertRaises(ValueError):
            self.check(root_pem=other, expected_root_sha256=hashlib.sha256(other).hexdigest())

    def test_tampering_trailing_and_malformed_bytes(self):
        modified = bytearray(self.reply)
        modified[-20] ^= 1
        for kwargs in ({"response": bytes(modified)}, {"response": self.reply + b"garbage"},
                       {"request": self.query + b"garbage"}, {"request": b"\x01"},
                       {"response": b""}, {"response": b"x" * (tc.MAX_DER + 1)}):
            with self.subTest(key=tuple(kwargs)), self.assertRaises(ValueError):
                self.check(**kwargs)

    def test_no_signed_accuracy(self):
        cfg = "\n".join(line for line in self.config.splitlines() if not line.startswith("accuracy="))
        with self.assertRaises(ValueError):
            self.check(response=self.sign(self.query, cfg))

    def test_too_early_or_late_and_uncertainty_boundary(self):
        now = dt.datetime.now(dt.timezone.utc)
        for issue, start in ((now + dt.timedelta(seconds=30), now + dt.timedelta(minutes=2)),
                             (now - dt.timedelta(minutes=2), now - dt.timedelta(seconds=30)),
                             (now - dt.timedelta(minutes=2), now + dt.timedelta(seconds=30))):
            with self.subTest(issue=issue, start=start):
                frozen = pc.freeze(synthetic_manifest(issue, start))
                query = tc.create_request(frozen)
                with self.assertRaises(ValueError):
                    self.check(frozen=frozen, request=query, response=self.sign(query),
                               clock_uncertainty_ms=60000)

    def test_expired_signer_rejected(self):
        # A separate signer certificate with known expired validity, but the same key.
        (self.path / "index.txt").write_text("", encoding="ascii")
        (self.path / "ca-serial").write_text("10\n", encoding="ascii")
        (self.path / "newcerts").mkdir(exist_ok=True)
        ca = """[ca]
default_ca=lab
[lab]
database=index.txt
serial=ca-serial
new_certs_dir=newcerts
certificate=root.pem
private_key=root.key
default_md=sha256
policy=policy
[policy]
commonName=supplied
[ts]
""" + self.ext
        (self.path / "ca.cnf").write_text(ca, encoding="ascii")
        self.run_ssl("ca", "-batch", "-config", "ca.cnf", "-extensions", "ts",
                     "-startdate", "20200101000000Z", "-enddate", "20200102000000Z",
                     "-in", "tsa.csr", "-out", "expired.pem", "-notext")
        reply = self.sign(self.query, self.config.replace("signer_cert=tsa.pem",
                                                          "signer_cert=expired.pem"))
        with self.assertRaises(ValueError):
            self.check(response=reply)

    def test_cli_roundtrip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "frozen.json").write_text(json.dumps(self.frozen), encoding="utf-8")
            args = [sys.executable, "-m", "tools.timestamp_ceremony"]
            command = [*args, "request", "--frozen", str(path / "frozen.json"),
                       "--output", str(path / "generated.tsq")]
            first = subprocess.run(command, capture_output=True, timeout=20)
            self.assertEqual(first.returncode, 0, first.stderr)
            generated = (path / "generated.tsq").read_bytes()
            again = subprocess.run(command, capture_output=True, timeout=20)
            self.assertEqual(again.returncode, 2)
            self.assertEqual((path / "generated.tsq").read_bytes(), generated)
            (path / "response.tsr").write_bytes(self.sign(generated))
            (path / "root.pem").write_bytes(self.root)
            result = subprocess.run([*args, "verify", "--frozen", str(path / "frozen.json"),
                                     "--request", str(path / "generated.tsq"),
                                     "--response", str(path / "response.tsr"),
                                     "--root-pem", str(path / "root.pem"),
                                     "--expected-root-sha256", self.pin,
                                     "--clock-uncertainty-ms", "1000"],
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], tc.STATUS)


if __name__ == "__main__":
    unittest.main()
