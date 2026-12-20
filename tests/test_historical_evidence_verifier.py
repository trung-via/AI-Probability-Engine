import contextlib
import io
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import historical_evidence_verifier as r7


class EvidenceIntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.raw = {name: bytes([i + 1]) for i, name in enumerate(r7._REQUIRED)}
        for name, raw in self.raw.items():
            (self.path / name).write_bytes(raw)
        self.r6_report = {
            "status": r7.r6.CHECKED, "provider_profile": "published-candidate",
            "external_trust_verified": False, "revocation_verified": False,
            "ocsp_verified": False, "crl_signature_coverage_checked": False,
            "gen_time": "2026-12-17T13:42:30.369000Z",
        }
        check = patch.object(r7.r6, "_verify", return_value=self.r6_report)
        self.verify = check.start()
        self.addCleanup(check.stop)

    def test_absent_artifacts_do_not_promote(self):
        out = r7.inspect_archive(self.path)
        self.assertEqual(out["decision"], "HOLD_HISTORICAL_EVIDENCE")
        self.assertEqual(out["status_at_gen_time"], "UNVERIFIED")
        self.assertEqual(out["independent_archive"], "UNVERIFIED")
        self.assertEqual(out["gate"], r7.r6.GATE)
        self.assertFalse(out["external_trust_verified"])
        self.assertIn("OCSP_ARTIFACT_ABSENT", out["reason_codes"])
        self.assertIn("ARCHIVE_ARTIFACT_ABSENT", out["reason_codes"])
        self.verify.assert_called_once_with(*self.raw.values(), None, profile=r7.r6._FREETSA)

    def test_opaque_ocsp_and_archive_never_elevate(self):
        self.r6_report["crl_signature_coverage_checked"] = True
        candidates = {
            "root_ca.crl": b"private CRL body fixture",
            "ocsp_request.der": b"original private bytes",
            "ocsp_response.der": b"good, signed now (untrusted fixture)",
            "archive_receipt.bin": b'{"proof_of_existence":true}',
        }
        for name, raw in candidates.items():
            (self.path / name).write_bytes(raw)
        out = r7.inspect_archive(self.path)
        self.verify.assert_called_once_with(*self.raw.values(), candidates["root_ca.crl"],
                                           profile=r7.r6._FREETSA)
        self.assertEqual(out["status_at_gen_time"], "UNVERIFIED")
        self.assertEqual(out["independent_archive"], "UNVERIFIED")
        self.assertTrue(out["crl_signature_coverage_checked"])
        self.assertIn("OCSP_ARTIFACT_UNASSESSED", out["reason_codes"])
        self.assertIn("ARCHIVE_ARTIFACT_UNASSESSED", out["reason_codes"])
        for name, raw in candidates.items():
            self.assertEqual(out["artifacts"][name],
                             {"sha256": r7._sha(raw), "size_bytes": len(raw)})
            self.assertNotIn(raw.decode(), r7.canonical_json(out))
            self.assertEqual((self.path / name).read_bytes(), raw)

    def test_missing_required_and_oversized_artifact_fail_before_r6(self):
        manifest = self.path / "manifest.json"
        manifest.unlink()
        with self.assertRaises(FileNotFoundError):
            r7.inspect_archive(self.path)
        manifest.write_bytes(b"a" * (r7.r6.MANIFEST_LIMIT + 1))
        with self.assertRaises(ValueError):
            r7.inspect_archive(self.path)
        self.verify.assert_not_called()

    def test_stable_path_and_descriptor_metadata_can_differ(self):
        path = self.path / "manifest.json"
        actual = os.fstat

        def different_times(fd):
            info = actual(fd)
            return SimpleNamespace(st_mode=info.st_mode, st_ino=info.st_ino,
                                   st_dev=info.st_dev, st_size=info.st_size,
                                   st_mtime_ns=info.st_mtime_ns - 100_000_000,
                                   st_ctime_ns=info.st_ctime_ns - 900_000_000)

        with patch.object(r7.os, "fstat", side_effect=different_times):
            self.assertEqual(r7._read_fixed(path, 16), self.raw[path.name])

    def test_path_or_descriptor_metadata_drift_is_rejected(self):
        path = self.path / "manifest.json"
        for interface in ("path", "descriptor"):
            with self.subTest(interface=interface):
                real = path.lstat if interface == "path" else os.fstat
                calls = 0

                def changed_on_second(*args):
                    nonlocal calls
                    calls += 1
                    info = real(*args)
                    return SimpleNamespace(
                        st_mode=info.st_mode, st_ino=info.st_ino,
                        st_dev=info.st_dev, st_size=info.st_size,
                        st_mtime_ns=info.st_mtime_ns + (100 if calls == 2 else 0),
                        st_ctime_ns=info.st_ctime_ns,
                    )

                target = Path if interface == "path" else r7.os
                member = "lstat" if interface == "path" else "fstat"
                with patch.object(target, member, side_effect=changed_on_second):
                    with self.assertRaisesRegex(ValueError, "artifact changed"):
                        r7._read_fixed(path, 16)
                self.assertEqual(calls, 2)

    def test_actual_size_mutation_before_final_path_check_is_rejected(self):
        path = self.path / "manifest.json"
        original = self.raw[path.name]
        actual = path.lstat
        calls = 0

        def mutate_on_final_path_check():
            nonlocal calls
            calls += 1
            if calls == 2:
                path.write_bytes(original + b"additional bytes")
            return actual()

        with patch.object(Path, "lstat", side_effect=mutate_on_final_path_check):
            with self.assertRaisesRegex(ValueError, "artifact changed"):
                r7._read_fixed(path, 64)
        self.assertEqual(calls, 2)
        self.assertNotEqual(path.read_bytes(), original)

    def test_directory_in_artifact_slot_is_not_absence(self):
        (self.path / "archive_receipt.bin").mkdir()
        with self.assertRaises(ValueError):
            r7.inspect_archive(self.path)
        self.verify.assert_not_called()

    def test_windows_reparse_metadata_is_rejected(self):
        class Reparse:
            st_mode = 0
            st_file_attributes = 0x400
        self.assertTrue(r7._linked(Reparse()))

    def test_symlink_artifact_is_not_absence_or_a_read(self):
        target = self.path / "manifest.json"
        try:
            (self.path / "archive_receipt.bin").symlink_to(target)
        except (OSError, NotImplementedError):
            # Windows CI may not grant symlink creation. The platform-neutral
            # test above still checks explicit reparse-metadata rejection.
            self.assertTrue(r7._linked(type("Link", (), {"st_mode": 0o120000})()))
            return
        with self.assertRaises(ValueError):
            r7.inspect_archive(self.path)
        self.verify.assert_not_called()

    def test_r6_rejection_is_not_signature_success(self):
        self.verify.side_effect = ValueError("private absolute path")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(r7.main(["--directory", str(self.path)]), 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue().strip(), "R7_EVIDENCE_INTAKE_REJECTED")

    def test_verified_signature_but_cli_exits_hold(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(r7.main(["--directory", str(self.path)]), 1)
        self.assertIn('"decision":"HOLD_HISTORICAL_EVIDENCE"', stdout.getvalue())
        self.assertNotIn(str(self.path), stdout.getvalue())

    def test_unexpected_r6_trust_assertion_fails_closed(self):
        self.r6_report["revocation_verified"] = True
        with self.assertRaises(ValueError):
            r7.inspect_archive(self.path)


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL unavailable: no cryptographic evidence")
class RealR6CompositionTests(unittest.TestCase):
    def test_real_synthetic_signature_still_held_without_historical_assessment(self):
        # Reuse the existing ephemeral TSA machinery; no provider traffic.
        import test_external_timestamp_pilot as r6_cases

        fixture_class = r6_cases.ExternalCryptoTests
        self.addCleanup(fixture_class.doClassCleanups)
        fixture_class.setUpClass()
        fixture = fixture_class()
        fixture.setUp()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            raw = {
                "manifest.json": fixture.raw, "request.tsq": fixture.query,
                "response.tsr": fixture.response, "cacert.pem": fixture.root,
                "tsa.crt": fixture.signer, "root_ca.crl": fixture.crl,
            }
            for name, value in raw.items():
                (path / name).write_bytes(value)
            # The override is test-only; the CLI cannot choose pins.
            with patch.object(r7.r6, "_FREETSA", fixture.profile):
                decision = r7.inspect_archive(path)
                self.assertEqual(decision["decision"], "HOLD_HISTORICAL_EVIDENCE")
                self.assertTrue(decision["crl_signature_coverage_checked"])
                self.assertEqual(decision["status_at_gen_time"], "UNVERIFIED")
                self.assertEqual(decision["independent_archive"], "UNVERIFIED")
                (path / "response.tsr").write_bytes(fixture.response + b"trailing")
                with self.assertRaises(ValueError):
                    r7.inspect_archive(path)


if __name__ == "__main__":
    unittest.main()
