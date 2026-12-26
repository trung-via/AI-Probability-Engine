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

    def test_additive_typed_world_audit_and_sensor_profiles(self):
        nominal = ref("nominal", "nominal_multiclass", "synthetic_world",
                      {"synthetic_world": 1400, "held_case": 560000, "arm_evaluation": 2800000},
                      "multiclass_brier", "SYNTHETIC", "world_paired_brier_normal_ci")
        audit = ref("audit", "target_label_audit", "synthetic_world",
                    {"synthetic_world": 1800, "held_case": 720000, "unique_audit_label": 460800},
                    "selection_regret", "SYNTHETIC", None)
        # Separate samples: audit labels can be more numerous than held cases.
        larger_audit = ref("bigaudit", "target_label_audit", "synthetic_world",
                           {"synthetic_world": 2, "held_case": 4, "unique_audit_label": 12},
                           "multiclass_brier", "SYNTHETIC", "world_paired_brier_normal_ci")
        sensor = ref("sensor", "binary_sensor_decision", "sensor_row",
                     {"sensor_row": 9752, "clock_hour_group": 164, "clock_date_group": 8},
                     "illustrative_paid_reject_cost", "PUBLIC_RETROSPECTIVE",
                     "clock_hour_1h_block_cost_bootstrap")
        sensor["comparisons"].append({"metric_id": "brier", "candidate": "C_Platt",
                                      "comparator": "A_raw", "interval": None})
        rehash(sensor)
        rows = [nominal, audit, larger_audit, sensor]
        self.assertTrue(all(verify_typed_evidence(r) == r for r in rows))
        report = summarize_typed_evidence(rows)
        self.assertEqual(report, summarize_typed_evidence(list(reversed(rows))))
        md = render_typed_evidence(report)
        for label in ("nominal_multiclass", "target_label_audit", "binary_sensor_decision",
                      "illustrative_paid_reject_cost", "clock_hour_1h_block_cost_bootstrap",
                      "selection_regret", "unique_audit_label=460800"):
            self.assertIn(label, md)
        self.assertNotIn("paired_count", report)

        variants = [
            dict(nominal, family="ordinal"), dict(nominal, cohort="PUBLIC_RETROSPECTIVE"),
            dict(nominal, counts={"synthetic_world": 2, "held_case": 1, "arm_evaluation": 5}),
            dict(nominal, counts={"synthetic_world": 2, "held_case": 5, "arm_evaluation": 4}),
            dict(audit, counts={"synthetic_world": 3, "held_case": 6, "unique_audit_label": 2}),
            dict(audit, counts={"synthetic_world": 3, "held_case": 6, "unique_audit_label": True}),
            dict(audit, counts={"synthetic_world": 3, "held_case": 6, "arm_evaluation": 12}),
            dict(sensor, cohort="SYNTHETIC"),
            dict(sensor, counts={"sensor_row": 20, "clock_hour_group": 21, "clock_date_group": 1}),
            dict(sensor, counts={"sensor_row": 20, "clock_hour_group": 5, "clock_date_group": 6}),
        ]
        for original, metric in ((sensor, "binary_log_loss"), (sensor, "brier"),
                                 (nominal, "clipped_multiclass_nll"), (nominal, "normalized_rps")):
            candidate = copy.deepcopy(original)
            candidate["comparisons"][0]["metric_id"] = metric
            variants.append(candidate)
        wrong = copy.deepcopy(audit)
        wrong["comparisons"][0]["interval"] = nominal["comparisons"][0]["interval"]
        variants.append(wrong)
        wrong = copy.deepcopy(sensor)
        wrong["comparisons"][0]["interval"]["method"] = "paired_bootstrap"
        variants.append(wrong)
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_typed_evidence(rehash(variant))

    def test_binary_synthetic_world_and_observed_N_profiles(self):
        binary = ref("binary_world", "binary_synthetic_world", "synthetic_world",
                     {"synthetic_world": 1500, "held_case": 900000, "arm_evaluation": 1800000},
                     "brier", "SYNTHETIC", "world_paired_binary_brier_normal_ci")
        gold = ref("gold_world", "binary_synthetic_world", "synthetic_world",
                   {"synthetic_world": 1440, "held_case": 576000, "arm_evaluation": 2880000,
                    "gold_calibration_pair": 184320},
                   "binary_log_loss", "SYNTHETIC", "world_paired_binary_log_loss_normal_ci")
        more_gold = ref("more_gold", "binary_synthetic_world", "synthetic_world",
                        {"synthetic_world": 2, "held_case": 4, "arm_evaluation": 8,
                         "gold_calibration_pair": 12}, "brier", "SYNTHETIC", None)
        count = ref("composition", "conditional_count_observed_N", "calendar_day",
                    {"calendar_day": 366}, "conditional_count_nll",
                    "PUBLIC_RETROSPECTIVE", "calendar_block_bootstrap")
        for metric in ("conditional_majority_event_brier", "conditional_count_interval_score_80",
                       "conditional_share_interval_score_80", "diagnostic_coverage_80",
                       "diagnostic_count_width_80", "diagnostic_signed_share_bias",
                       "diagnostic_absolute_share_error"):
            count["comparisons"].append({"metric_id": metric, "candidate": "C", "comparator": "B",
                                         "interval": None})
        rehash(count)
        rows = [binary, gold, more_gold, count]
        self.assertTrue(all(verify_typed_evidence(r) == r for r in rows))
        report = summarize_typed_evidence(rows)
        self.assertEqual(report, summarize_typed_evidence(list(reversed(rows))))
        md = render_typed_evidence(report)
        for value in ("binary_synthetic_world", "gold_calibration_pair=184320",
                      "conditional_count_observed_N", "conditional_majority_event_brier",
                      "diagnostic_coverage_80", "diagnostic_count_width_80"):
            self.assertIn(value, md)
        self.assertNotIn("paired_count", report)

        variants = [dict(binary, family="nominal_multiclass"), dict(binary, cohort="PUBLIC_RETROSPECTIVE"),
                    dict(binary, counts={"synthetic_world": 3, "held_case": 2, "arm_evaluation": 8}),
                    dict(binary, counts={"synthetic_world": 3, "held_case": 4, "arm_evaluation": 2}),
                    dict(gold, counts={"synthetic_world": 3, "held_case": 4, "arm_evaluation": 8,
                                       "gold_calibration_pair": 2}),
                    dict(gold, counts={"synthetic_world": 3, "held_case": 4, "arm_evaluation": 8,
                                       "gold_calibration_pair": True}),
                    dict(gold, counts={"synthetic_world": 3, "held_case": 4, "arm_evaluation": 8,
                                       "unique_audit_label": 12}),
                    dict(count, cohort="SYNTHETIC"), dict(count, family="count"),
                    dict(count, counts={"calendar_day": 366, "total_visits": 762801})]
        for base, metric in ((binary, "weighted_source_proxy"), (binary, "effective_sample_size"),
                             (binary, "multiclass_brier"), (binary, "binary_log_loss"),
                             (gold, "brier"), (count, "conditional_majority_event_brier"),
                             (count, "diagnostic_coverage_80"), (count, "diagnostic_count_width_80"),
                             (count, "diagnostic_signed_share_bias"), (count, "count_nll")):
            wrong = copy.deepcopy(base)
            if base is count and metric != "count_nll":
                # Replace the other rows to isolate the invalid interval-metric
                # binding rather than fail on the duplicate comparison identity.
                wrong["comparisons"] = [wrong["comparisons"][0]]
            wrong["comparisons"][0]["metric_id"] = metric
            variants.append(wrong)
        wrong = copy.deepcopy(count)
        wrong["comparisons"][0]["interval"]["method"] = "paired_bootstrap"
        variants.append(wrong)
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_typed_evidence(rehash(variant))

    def test_joint_count_series_and_discrete_pit_profiles(self):
        real_joint = ref("real_joint", "joint_count_calendar", "calendar_day",
                         {"calendar_day": 366, "train_calendar_day": 365, "arm_evaluation": 1098},
                         "joint_count_nll", "PUBLIC_RETROSPECTIVE", "calendar_block_bootstrap")
        synth_joint = ref("synth_joint", "joint_count_synthetic_world", "synthetic_world",
                          {"synthetic_world": 1200, "train_case": 288000,
                           "held_case": 360000, "arm_evaluation": 1080000},
                          "conditional_component_count_nll", "SYNTHETIC",
                          "world_paired_conditional_nll_normal_ci")
        item = ref("item_month", "count_item_month", "item_series",
                   {"item_series": 2509, "shared_month": 12, "held_cell": 30108},
                   "zero_event_brier", "PUBLIC_RETROSPECTIVE", "synchronized_month_block_bootstrap")
        synthetic = ref("count_series", "count_synthetic_series", "synthetic_series",
                        {"synthetic_series": 2240, "regime_budget_cell": 14, "held_cell": 215040},
                        "count_nll", "SYNTHETIC", "synthetic_series_paired_nll_bootstrap")
        pit = ref("pit", "discrete_pit_diagnostic", "synthetic_world",
                  {"synthetic_world": 1600, "simulated_count": 409600},
                  "diagnostic_exact_randomized_pit_tv", "SYNTHETIC", None)
        for metric in ("diagnostic_sample_raw_pit_tv", "diagnostic_sample_randomized_pit_tv",
                       "diagnostic_sample_fractional_pit_tv", "diagnostic_exact_raw_pit_tv",
                       "diagnostic_group_exact_randomized_pit_tv",
                       "diagnostic_lag_observed_correlation", "diagnostic_lag_randomized_pit_correlation"):
            pit["comparisons"].append({"metric_id": metric, "candidate": "C", "comparator": "B", "interval": None})
        rehash(pit)
        rows = [real_joint, synth_joint, item, synthetic, pit]
        self.assertTrue(all(verify_typed_evidence(r) == r for r in rows))
        report = summarize_typed_evidence(rows)
        self.assertEqual(report, summarize_typed_evidence(list(reversed(rows))))
        md = render_typed_evidence(report)
        for value in ("joint_count_nll", "conditional_component_count_nll",
                      "shared_month=12", "zero_event_brier", "synthetic_series_paired_nll_bootstrap",
                      "diagnostic_exact_randomized_pit_tv", "diagnostic_sample_fractional_pit_tv"):
            self.assertIn(value, md)
        self.assertNotIn("paired_count", report)

        variants = [dict(real_joint, family="conditional_count_observed_N"),
                    dict(real_joint, counts={"calendar_day": 366, "train_calendar_day": 365, "arm_evaluation": 365}),
                    dict(synth_joint, cohort="PUBLIC_RETROSPECTIVE"),
                    dict(synth_joint, counts={"synthetic_world": 3, "train_case": 2, "held_case": 4, "arm_evaluation": 8}),
                    dict(synth_joint, counts={"synthetic_world": 3, "train_case": 6, "held_case": 2, "arm_evaluation": 8}),
                    dict(item, family="count"), dict(item, cohort="SYNTHETIC"),
                    dict(item, counts={"item_series": 2, "shared_month": 3, "held_cell": 7}),
                    dict(item, counts={"item_series": 2, "shared_month": 3, "held_cell": 1}),
                    dict(synthetic, counts={"synthetic_series": 2, "regime_budget_cell": 3, "held_cell": 8}),
                    dict(pit, counts={"synthetic_world": 3, "simulated_count": 2}),
                    dict(pit, cohort="PUBLIC_RETROSPECTIVE")]
        for base, metric in ((real_joint, "joint_coverage"), (real_joint, "diagnostic_marginal_total_coverage_80"),
                             (synth_joint, "joint_count_nll"), (synth_joint, "marginal_total_count_nll"),
                             (item, "conditional_majority_event_brier"), (synthetic, "zero_event_brier"),
                             (synthetic, "oracle_regret"), (pit, "count_nll"), (pit, "brier")):
            wrong = copy.deepcopy(base)
            wrong["comparisons"] = [wrong["comparisons"][0]]
            wrong["comparisons"][0]["metric_id"] = metric
            variants.append(wrong)
        wrong = copy.deepcopy(pit)
        wrong["comparisons"][0]["interval"] = real_joint["comparisons"][0]["interval"]
        variants.append(wrong)
        wrong = copy.deepcopy(item)
        wrong["comparisons"][0]["interval"]["method"] = "calendar_block_bootstrap"
        variants.append(wrong)
        for variant in variants:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_typed_evidence(rehash(variant))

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
