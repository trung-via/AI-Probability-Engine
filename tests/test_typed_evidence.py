"""Optional M12/M14 reference lane: declarations, never pooled scores."""
import copy
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ape.core import canonical_json, fingerprint
from ape.dashboard import MAX_RECEIPT_BYTES, render_typed_evidence, summarize_typed_evidence
from ape.research_memory import seal_typed_evidence, verify_typed_evidence


def ref(attempt_id="binary", family="binary", unit="station_day",
        counts=None, metric="brier", cohort="PUBLIC_RETROSPECTIVE",
        interval_method="date_block_bootstrap"):
    digest = hashlib.sha256(attempt_id.encode()).hexdigest()
    return seal_typed_evidence({
        "attempt_id": attempt_id, "family": family, "cohort": cohort,
        "status": "EVALUATED_REFERENCE", "protocol_sha256": "a"*64,
        "archive_sha256": "b"*64, "evidence_sha256": digest,
        "evaluation_unit": unit,
        "counts": {"station_day": 10, "date_group": 4} if counts is None else counts,
        "comparisons": [{"metric_id": metric, "candidate": "C", "comparator": "B",
                         "interval": None if interval_method is None else {
                             "method": interval_method, "evidence_sha256": digest,
                             "member_key": "paired_interval"}}],
        "failure_reason": None, "formal_gate_advanced": False,
    })


def failure():
    return seal_typed_evidence({
        "attempt_id": "source403", "family": "count", "cohort": "PRE_DATA_SOURCE_FAILURE",
        "status": "PRE_DATA_NO_SCORE", "protocol_sha256": "a"*64, "archive_sha256": "b"*64,
        "evidence_sha256": "d"*64, "evaluation_unit": None, "counts": None,
        "comparisons": [], "failure_reason": "HTTP_403", "formal_gate_advanced": False,
    })


def rehash(reference):
    reference["reference_sha256"] = fingerprint({k: v for k, v in reference.items()
                                                  if k != "reference_sha256"})
    return reference


class TypedEvidenceTests(unittest.TestCase):
    def test_families_render_separately_and_deterministically(self):
        refs = [ref(), ref("count", "count", "calendar_day", {"calendar_day": 366},
                           "count_nll", interval_method="calendar_block_bootstrap"),
                ref("ordinal", "ordinal", "specimen_row",
                    {"specimen_row": 4898, "feature_group": 3961}, "normalized_rps",
                    "PUBLIC_RETROSPECTIVE_NON_TEMPORAL", "feature_group_bootstrap"),
                ref("survival", "survival_horizon", "horizon_cell",
                    {"horizon_cell": 1800000, "evaluation_case": 600000, "synthetic_world": 1000},
                    "ipcw_horizon_brier", "SYNTHETIC", "synthetic_world_monte_carlo"),
                ref("quantile", "quantile", "forecast_pair", {"forecast_pair": 5},
                    "wis", interval_method="paired_bootstrap"), failure()]
        before = canonical_json(refs)
        report = summarize_typed_evidence(refs)
        self.assertEqual(report, summarize_typed_evidence(list(reversed(refs))))
        self.assertEqual(report["attempt_count"], 6)
        self.assertNotIn("paired_count", report)
        self.assertNotIn("scores", report)
        md = render_typed_evidence(report)
        for expected in ("count_nll", "normalized_rps", "ipcw_horizon_brier", "wis", "SYNTHETIC",
                         "HTTP_403", "not independent totals or pooled scores", "Formal gates advanced: **False**"):
            self.assertIn(expected, md)
        self.assertNotIn("model_sha256", md)
        self.assertEqual(before, canonical_json(refs))

    def test_rehashed_invalid_family_unit_metric_and_lane(self):
        base = ref()
        variants = [dict(base, family="count"), dict(base, evaluation_unit="specimen_row"),
                    dict(base, family="unknown"), dict(base, cohort="PRE_DATA_SOURCE_FAILURE"),
                    dict(base, formal_gate_advanced=0), dict(base, formal_gate_advanced=True),
                    dict(base, counts={"station_day": 4, "date_group": 5}),
                    dict(base, counts={"station_day": 4, "date_group": True}),
                    dict(base, counts={"station_day": 0, "date_group": 0}),
                    dict(base, attempt_id="bad/path|secret"), dict(base, protocol_sha256="UNKNOWN")]
        for metric in ("count_nll", "binary_logloss", "multiclass_brier", "normalized_rps"):
            candidate = copy.deepcopy(base)
            candidate["comparisons"][0]["metric_id"] = metric
            variants.append(candidate)
        candidate = copy.deepcopy(base)
        candidate["comparisons"][0]["interval"]["method"] = "feature_group_bootstrap"
        variants.append(candidate)
        candidate = copy.deepcopy(base)
        candidate["comparisons"][0]["comparator"] = "C"
        variants.append(candidate)
        candidate = copy.deepcopy(base)
        candidate["comparisons"].append(copy.deepcopy(candidate["comparisons"][0]))
        variants.append(candidate)
        survival = ref("survival", "survival_horizon", "horizon_cell",
                       {"horizon_cell": 30, "evaluation_case": 10, "synthetic_world": 2},
                       "horizon_brier", "SYNTHETIC", "synthetic_world_monte_carlo")
        variants.append(dict(survival, cohort="PUBLIC_RETROSPECTIVE"))
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_typed_evidence(rehash(variant))

    def test_pre_data_failure_cannot_invent_scores_or_hashes(self):
        base = failure()
        self.assertEqual(verify_typed_evidence(base), base)
        for variant in (dict(base, counts={"calendar_day": 0}), dict(base, evaluation_unit="calendar_day"),
                        dict(base, failure_reason=None), dict(base, model_sha256="a"*64),
                        dict(base, data_sha256="a"*64), dict(base, comparisons=ref()["comparisons"]),
                        dict(base, scores=0), dict(base, cohort="PUBLIC_RETROSPECTIVE")):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_typed_evidence(rehash(variant))

    def test_duplicates_tamper_and_report_rehash(self):
        base = ref()
        for rows in ([base, base], [base, rehash(dict(base, attempt_id="alias"))],
                     [base, rehash(dict(base, evidence_sha256="e"*64))],
                     [dict(base, attempt_id="tampered")], [], [None], [base]*129):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                summarize_typed_evidence(rows)
        report = summarize_typed_evidence([base])
        for variant in (dict(report, attempt_count=True), dict(report, formal_gates_advanced=0),
                        dict(report, attempt_count=2), dict(report, pooled_score=0)):
            variant["report_sha256"] = fingerprint({k: v for k, v in variant.items()
                                                    if k != "report_sha256"})
            with self.assertRaises(ValueError):
                render_typed_evidence(variant)

    def test_actual_cli_atomic_sanitized_and_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "good.json"
            bad = root / "private-invalid.json"
            no_score = root / "failure.json"
            good.write_text(canonical_json(ref()), encoding="utf-8")
            no_score.write_text(canonical_json(failure()), encoding="utf-8")
            bad.write_text(canonical_json(rehash(dict(ref(), family="count"))), encoding="utf-8")
            def run(*args):
                return subprocess.run([sys.executable, "-m", "ape.dashboard", *map(str, args)],
                                      capture_output=True, text=True, encoding="utf-8",
                                      env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            duplicate_key = root / "private-duplicate-key.json"
            duplicate_key.write_text('{"version":1,"version":2}', encoding="utf-8")
            large = root / "private-oversize.json"
            large.write_bytes(b" " * (MAX_RECEIPT_BYTES+1))
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            result = run("--typed-evidence", good, no_score)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, run("--typed-evidence", no_score, good).stdout)
            self.assertIn("Attempts: 2", result.stdout)
            self.assertNotIn(str(root), result.stdout)
            for args in ((good, bad), (good, root/"private-missing.json"), (good, good),
                         (good, duplicate_key), (good, large),
                         (good, "--receipts", bad), (good, "--registry", bad),
                         (good, "--typed-evidence", no_score), ()):
                result = run("--typed-evidence", *args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "APE dashboard refused invalid or unavailable input.\n")
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})


if __name__ == "__main__":
    unittest.main()
