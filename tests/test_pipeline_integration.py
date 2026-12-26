"""Integration closure without touching the frozen core."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from ape.calibration import fit_isotonic_calibrator, fit_platt_calibrator
from ape.core import canonical_json, fingerprint
from ape.dashboard import render_markdown, summarize_receipts
from ape.logistic import fit_logistic
from ape.mathematics import (brier_decomposition, empirical_crps, empirical_energy_score,
                             weighted_interval_score)
from ape.prospective import reconcile_manifest, verify_forecast_manifest
from ape.research_memory import verify_exploratory_receipt
from ape.validation import audit_features
from tools import demo_pipeline as demo


class PipelineIntegrationTests(unittest.TestCase):
    def test_deterministic_native_entrypoint(self):
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, str(root/"tools/demo_pipeline.py")]
        first = subprocess.check_output(command, cwd=root)
        second = subprocess.check_output(command, cwd=root)
        self.assertEqual(first, second)
        result = json.loads(first)
        self.assertEqual(first.decode().strip(), canonical_json(result))
        self.assertEqual(canonical_json(result), canonical_json(demo.run_fixture()))
        self.assertTrue(result["synthetic_only"])
        self.assertIs(result["formal_gates_advanced"], False)
        self.assertEqual(result["integration_sha256"], fingerprint(
            {k: v for k, v in result.items() if k != "integration_sha256"}))

    def test_lineage_split_and_train_calibration_only(self):
        samples, records, outcomes = demo.synthetic_fixture()
        split = demo._split(samples)
        self.assertEqual((len(split.train), len(split.calibration), len(split.test), len(split.purged)),
                         (29, 23, 6, 2))
        self.assertTrue(all(s.label_available_at < split.calibration_start for s in split.train))
        self.assertTrue(all(s.label_available_at < split.test_start for s in split.calibration))
        self.assertEqual({s.sample_id for s in split.purged}, {"o04-e5", "o08-e5"})
        result = demo.run_fixture()
        pre = result["pre_outcome"]
        self.assertEqual(result["split_sha256"], split.digest)
        self.assertEqual(result["split"], asdict(split))
        self.assertEqual(result["pre_outcome_sha256"], fingerprint(pre))
        by_id = {s.sample_id: s for s in samples}
        catalog = {(r.revision.entity, r.revision.feature, r.revision.event_at,
                    r.revision.revision_id): r for r in records}
        rows = {r["sample_id"]: r for r in pre["source"]["features"]}
        self.assertEqual(set(rows), set(by_id))
        for ident, row in rows.items():
            sample = by_id[ident]
            selected = tuple(catalog[(r["revision"]["entity"], r["revision"]["feature"],
                                      r["revision"]["event_at"], r["revision"]["revision_id"])]
                             for r in row["used"])
            self.assertEqual({s.revision.entity for s in selected},
                             {sample.entity, demo.SHARED[0]})
            self.assertTrue(all(s.revision.available_at <= sample.origin for s in selected))
            self.assertTrue(all(s.revision.revision_id == "v1" for s in selected))
            self.assertEqual(row["lineage_sha256"], audit_features(
                sample, [s.revision for s in selected], [r.revision for r in records],
                shared_entities=demo.SHARED))
            self.assertEqual(row["values"], {
                "local": next(r.value for r in selected if r.revision.entity == sample.entity),
                "macro": next(r.value for r in selected if r.revision.entity == demo.SHARED[0])})
        eligible = {s.sample_id: outcomes[s.sample_id] for s in split.train + split.calibration}
        self.assertEqual(pre["source"]["fit_labels"], eligible)
        row = lambda s: tuple(rows[s.sample_id]["values"][k.name] for k in demo.SPEC)
        train = fit_logistic([row(s) for s in split.train],
                             [int(outcomes[s.sample_id][0] > 0) for s in split.train],
                             penalty=demo.CONFIG["penalty"])
        self.assertEqual(pre["model"]["logistic"], asdict(train))
        cal = [(s.sample_id, train.predict(row(s)), int(outcomes[s.sample_id][0] > 0))
               for s in split.calibration]
        platt = fit_platt_calibrator(split, cal, epsilon=demo.CONFIG["epsilon"],
                                    penalty=demo.CONFIG["penalty"])
        self.assertEqual(pre["model"]["platt"], asdict(platt))
        self.assertEqual(pre["model"]["isotonic_diagnostic_only"],
                         asdict(fit_isotonic_calibrator(split, cal)))
        with self.assertRaisesRegex(ValueError, "fit labels"):
            demo._prepare(samples, records, outcomes, split)

    def test_future_perturbation_changes_no_pre_outcome_commitment(self):
        samples, records, outcomes = demo.synthetic_fixture()
        original = demo._run_fixture(samples, records, outcomes)
        cutoff = max(s.origin for s in samples)
        mutated = tuple(replace(r, value=r.value+1111.,
                                revision=replace(r.revision, revision_id=r.revision.revision_id + '-future'))
                        if r.revision.available_at > cutoff else r for r in records)
        self.assertNotEqual(records, mutated)
        # Mutate only records unavailable at that row's actual origin; this
        # also exercises later v2 revisions of currently eligible event keys.
        for sample in samples:
            changed = tuple(replace(r, value=r.value-999.) if r.revision.available_at > sample.origin else r
                            for r in records)
            self.assertNotEqual(records, changed)
            self.assertEqual(demo.feature_bundle(sample, records), demo.feature_bundle(sample, changed))
        self.assertEqual(demo._run_fixture(samples, mutated, outcomes), original)
        # Perturb actual held values; do not let those labels touch model,
        # calibration, feature/source or pre-issue manifest commitments.
        ids = {s.sample_id for s in demo._split(samples).test}
        changed_labels = {i: (v[0]+23., v[1]-11.) if i in ids else v
                          for i, v in outcomes.items()}
        held_changed = demo._run_fixture(samples, mutated, changed_labels)
        self.assertEqual(original["pre_outcome"], held_changed["pre_outcome"])
        self.assertEqual(original["pre_outcome_sha256"], held_changed["pre_outcome_sha256"])
        self.assertNotEqual(original["observation_source_sha256"], held_changed["observation_source_sha256"])
        self.assertNotEqual(original["integration_sha256"], held_changed["integration_sha256"])
        # Genuine eligible source change must affect the committed source
        # and at least one forecast, ruling out an inert/fake feature path.
        eligible = tuple(replace(r, value=r.value+1.) if
                         r.revision.entity == "SYNTH-0" and r.revision.revision_id == "v1"
                         and r.revision.available_at <= cutoff else r for r in records)
        eligible_changed = demo._run_fixture(samples, eligible, outcomes)
        self.assertNotEqual(original["pre_outcome"]["manifests"]["binary"]["source_sha256"],
                            eligible_changed["pre_outcome"]["manifests"]["binary"]["source_sha256"])
        self.assertNotEqual(original["pre_outcome"]["predictions"],
                            eligible_changed["pre_outcome"]["predictions"])

    def test_manifest_native_receipts_and_dashboard(self):
        result = demo.run_fixture()
        pre = result["pre_outcome"]
        source = result["observation_source"]
        self.assertEqual(result["observation_source_sha256"], fingerprint(source))
        observed = {r["target_id"]: r["label"] for r in source["targets"]}
        self.assertEqual([i for i, v in observed.items() if v is None], ["o09-e5"])
        receipts = []
        for kind, manifest in pre["manifests"].items():
            self.assertEqual(manifest, verify_forecast_manifest(manifest))
            for key in ("source", "protocol", "config", "model", "baseline"):
                self.assertEqual(manifest[key+"_sha256"], fingerprint(pre[key]))
            self.assertEqual(pre["predictions_sha256"], fingerprint(pre["predictions"]))
            rec = result["reconciliations"][kind]
            self.assertEqual(rec["manifest_sha256"], manifest["manifest_sha256"])
            self.assertEqual(rec["reconciliation_sha256"], fingerprint(
                {k: v for k, v in rec.items() if k != "reconciliation_sha256"}))
            self.assertEqual(rec["outcomes_sha256"], fingerprint(rec["outcomes"]))
            self.assertEqual(rec["outcomes"]["source_sha256"], fingerprint(source))
            self.assertEqual(rec["unknown_count"], 1)
            self.assertEqual(rec["resolved_count"], 5)
            self.assertTrue(rec["bootstrap"]["interval_computed"])
            self.assertEqual([r["target_id"] for r in rec["outcomes"]["targets"] if r["label"] is None],
                             ["o09-e5"])
            receipt = verify_exploratory_receipt(rec["receipt"])
            self.assertEqual(receipt["paired_count"], 5)
            self.assertEqual(receipt["source_sha256"], fingerprint(
                {k: v for k, v in rec.items() if k not in ("receipt", "reconciliation_sha256")}))
            self.assertEqual(receipt["protocol_sha256"], manifest["protocol_sha256"])
            self.assertEqual(receipt["model_sha256"], manifest["model_sha256"])
            self.assertEqual(rec, reconcile_manifest(manifest, rec["outcomes"], **{
                "block_length": demo.CONFIG["bootstrap"]["block_length"],
                "seed": demo.CONFIG["bootstrap"]["seed"],
                "bootstrap_replicates": demo.CONFIG["bootstrap"]["replicates"]}))
            receipts.append(receipt)
        self.assertEqual(result["dashboard"], summarize_receipts(receipts))
        self.assertEqual(result["dashboard"]["paired_count"], 10)
        self.assertEqual(result["dashboard_markdown"], render_markdown(result["dashboard"]))
        self.assertEqual(result["calibration"]["platt"]["count"], 6)
        self.assertEqual(result["calibration"]["isotonic"]["count"], 6)
        self.assertGreater(result["calibration"]["available_at"], source["reconciled_at"])
        self.assertEqual(result["calibration"]["rows_sha256"], fingerprint(result["calibration"]["rows"]))
        # Compare all reported supplemental scores with the same matched
        # native receipt and exact pre-issue ensemble/quantile predictions.
        preds = {r["target_id"]: r for r in pre["predictions"]}
        ids = [i for i, v in observed.items() if v is not None]
        for arm in ("baseline", "candidate"):
            binary = {r["target_id"]: r[arm] for r in pre["manifests"]["binary"]["targets"]}
            quantile = {r["target_id"]: r[arm] for r in pre["manifests"]["quantile"]["targets"]}
            brier = brier_decomposition([binary[i] for i in ids], [int(observed[i][0] > 0) for i in ids],
                                        bins=demo.CONFIG["bins"])
            self.assertEqual(result["matched_brier_decomposition"][arm], brier)
            self.assertEqual(brier["raw_brier"], result["reconciliations"]["binary"]["receipt"]["scores"][arm]["brier"])
            wis = weighted_interval_score([quantile[i] for i in ids], [observed[i][0] for i in ids],
                                           quantiles=demo.CONFIG["quantiles"])
            self.assertEqual(wis, result["matched_continuous_scores"][arm]["wis"])
            self.assertEqual(wis, result["reconciliations"]["quantile"]["receipt"]["scores"][arm]["wis"])
            laws = [pre["baseline"]["ensemble"] if arm == "baseline" else preds[i]["candidate_ensemble"]
                    for i in ids]
            from statistics import mean
            self.assertEqual(result["matched_continuous_scores"][arm]["crps"],
                             mean(empirical_crps([v[0] for v in law], observed[i][0])
                                  for law, i in zip(laws, ids)))
            self.assertEqual(result["matched_continuous_scores"][arm]["energy_score"],
                             mean(empirical_energy_score(law, observed[i]) for law, i in zip(laws, ids)))
        self.assertEqual(list(result["matched_brier_bootstrap"]["loss_difference_ci95"]),
                         result["reconciliations"]["binary"]["receipt"]["paired_bootstrap_ci"])

    def test_no_network(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            self.assertTrue(demo.run_fixture()["synthetic_only"])


if __name__ == "__main__":
    unittest.main()
