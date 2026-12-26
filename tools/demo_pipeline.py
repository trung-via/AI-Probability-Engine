"""Deterministic, synthetic-only integration demo; not a forecasting or custody gate."""
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import math
from pathlib import Path
from statistics import mean
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ape.calibration import (evaluate_calibration, fit_isotonic_calibrator,
                             fit_platt_calibrator)
from ape.core import canonical_json, code_fingerprint, fingerprint, parse_json, timestamp
from ape.dashboard import read_receipts, render_markdown, summarize_receipts
from ape.features import FeatureRecord, FeatureSpec, build_causal_features
from ape.logistic import fit_logistic
from ape.mathematics import (brier_decomposition, empirical_crps, empirical_energy_score,
                             paired_block_bootstrap, weighted_interval_score)
from ape.prospective import (reconcile_manifest, seal_forecast_manifest,
                             verify_forecast_manifest)
from ape.research_memory import verify_exploratory_receipt
from ape.validation import (FeatureRevision, Sample, audit_features,
                            rolling_origin_splits)

SHARED = ("SYNTH_MACRO",)
SPEC = (FeatureSpec("local", "level", "lag", 1),
        FeatureSpec("macro", "rate", "lag", 1, entity=SHARED[0]))
CONFIG = {"train_origins": 5, "calibration_origins": 4, "test_origins": 1,
          "penalty": .02, "epsilon": 1e-12, "quantiles": [.1, .5, .9],
          "bins": 3, "bootstrap": {"block_length": 1, "replicates": 200, "seed": 30},
          "continuous_shift": [2., 1.], "synthetic_only": True}


def _utc(t):
    return t.isoformat(timespec="microseconds").replace("+00:00", "Z")


def target_start(sample):
    return _utc(timestamp(sample.label_end) - timedelta(hours=6))


def synthetic_fixture():
    """Explicit synthetic revisions and labels; the last label arrives late.

    Six entities share each origin, with three future target dates. Labels on
    entity 5 have a deliberately delayed publication at the next origin;
    this exercises both split purging and explicit UNKNOWN at reconciliation.
    """
    start = datetime(2020, 1, 1, tzinfo=timezone.utc)
    samples, records, labels = [], [], {}
    for i in range(10):
        origin = start + timedelta(days=4*i)
        event = _utc(origin - timedelta(hours=1))
        available = _utc(origin - timedelta(minutes=30))
        revised = _utc(origin + timedelta(hours=2))
        macro = float((i % 5) - 2)
        for entity, feature, value in [(SHARED[0], "rate", macro)] + [
                (f"SYNTH-{j}", "level", float((2*i + j) % 7 - 3)) for j in range(6)]:
            records.append(FeatureRecord(FeatureRevision(entity, feature, event, available, "v1"), value))
            records.append(FeatureRecord(FeatureRevision(entity, feature, event, revised, "v2"), value + 100.))
        for j in range(6):
            entity = f"SYNTH-{j}"
            ident = f"o{i:02d}-e{j}"
            end = origin + timedelta(days=1+j//2, hours=6)
            release = origin + timedelta(days=4) if j == 5 else end + timedelta(hours=2)
            samples.append(Sample(ident, entity, _utc(origin), _utc(end), _utc(release)))
            local = (2*i + j) % 7 - 3
            # Declared, deterministic synthetic vector; no real-world target.
            y = float(2*local + macro + ((i + j) % 3 - 1)*2)
            labels[ident] = (y, float(y/2. + ((i + 2*j) % 3 - 1)))
    return tuple(samples), tuple(records), labels


def _split(samples):
    (fold,) = tuple(rolling_origin_splits(
        samples, train_origins=CONFIG["train_origins"],
        calibration_origins=CONFIG["calibration_origins"], test_origins=CONFIG["test_origins"]))
    return fold.split


def feature_bundle(sample, records):
    """Bind actual value bytes as well as the native metadata lineage digest."""
    values, selected, digest = build_causal_features(sample, records, SPEC, shared_entities=SHARED)
    if audit_features(sample, selected, (r.revision for r in records),
                      shared_entities=SHARED) != digest:
        raise ValueError("feature lineage mismatch")
    catalog = {r.revision: r.value for r in records}
    return {"sample_id": sample.sample_id, "values": values,
            "used": [{"revision": asdict(r), "value": catalog[r]} for r in selected],
            "lineage_sha256": digest}


def _binary(vector):
    return int(vector[0] > 0.)


def _quantiles(ensemble):
    values = sorted(v[0] for v in ensemble)
    # Left-continuous inverse empirical CDF; exact same law scored by CRPS.
    return [values[math.ceil(q*len(values))-1] for q in CONFIG["quantiles"]]


def _prepare(samples, records, fit_labels, split):
    """Pre-issuance seam: caller supplies only eligible train/calibration labels."""
    fit_ids = {s.sample_id for s in split.train + split.calibration}
    if set(fit_labels) != fit_ids:
        raise ValueError("fit labels must match train/calibration IDs only")
    features = [feature_bundle(s, records) for s in sorted(samples, key=lambda s: s.sample_id)]
    by_id = {r["sample_id"]: r for r in features}

    def row(s):
        return tuple(by_id[s.sample_id]["values"][spec.name] for spec in SPEC)

    train = [fit_labels[s.sample_id] for s in split.train]
    ys = [_binary(v) for v in train]
    model = fit_logistic([row(s) for s in split.train], ys, penalty=CONFIG["penalty"])
    cal = [(s.sample_id, model.predict(row(s)), _binary(fit_labels[s.sample_id]))
           for s in split.calibration]
    platt = fit_platt_calibrator(split, cal, epsilon=CONFIG["epsilon"], penalty=CONFIG["penalty"])
    isotonic = fit_isotonic_calibrator(split, cal)
    rate = mean(ys)
    model_body = {"logistic": asdict(model), "platt": asdict(platt),
                  "isotonic_diagnostic_only": asdict(isotonic),
                  "train_ensemble": train, "continuous_shift": CONFIG["continuous_shift"]}
    baseline = {"probability": rate, "ensemble": train}
    protocol = {"id": "P30-01-SYNTHETIC", "split_sha256": split.digest,
                "spec": [asdict(s) for s in SPEC], "shared_entities": SHARED,
                "config_sha256": fingerprint(CONFIG),
                "limitations": "one tiny synthetic fold; no scientific or live evidence"}
    source = {"features": features, "fit_labels": fit_labels,
              "sample_metadata": [asdict(s) for s in sorted(samples, key=lambda s: s.sample_id)]}
    # Never fingerprint the full raw feed or held labels into a forecast:
    # only selected as-of metadata and actual value commitments enter source.
    refs = {"protocol_sha256": fingerprint(protocol), "model_sha256": fingerprint(model_body),
            "baseline_sha256": fingerprint(baseline), "config_sha256": fingerprint(CONFIG),
            "source_sha256": fingerprint(source),
            "code_sha256": fingerprint({"core": code_fingerprint(),
                                        "demo": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})}
    origins = {s.origin for s in split.test}
    if len(origins) != 1:
        raise ValueError("fixture manifest needs one common issue origin")
    cutoff = origins.pop()
    issued = _utc(timestamp(cutoff) + timedelta(hours=1))
    common = {**refs, "cutoff": cutoff, "issued_at": issued, "formal_gate_advanced": False}
    predictions, binary_targets, quantile_targets = [], [], []
    for s in sorted(split.test, key=lambda s: (target_start(s), s.sample_id)):
        raw = model.predict(row(s))
        p = platt.predict(raw)
        # Separate didactic continuous law: an explicit location shift of
        # the equal-weight training joint ensemble, not a claimed joint
        # coherence constraint between this law and the binary predictor.
        shift = [v*(p-rate) for v in CONFIG["continuous_shift"]]
        ensemble = [tuple(x+d for x, d in zip(v, shift)) for v in train]
        targets = {"target_id": s.sample_id, "target_start": target_start(s), "target_end": s.label_end}
        binary_targets.append({**targets, "baseline": rate, "candidate": p})
        quantile_targets.append({**targets, "baseline": _quantiles(train),
                                 "candidate": _quantiles(ensemble)})
        predictions.append({"target_id": s.sample_id, "raw": raw, "platt": p,
                            "isotonic_diagnostic": isotonic.predict(raw), "candidate_ensemble": ensemble})
    manifests = {
        "binary": seal_forecast_manifest({**common, "kind": "binary", "epsilon": CONFIG["epsilon"],
                                          "targets": binary_targets}),
        "quantile": seal_forecast_manifest({**common, "kind": "quantile", "quantiles": CONFIG["quantiles"],
                                            "targets": quantile_targets}),
    }
    pre = {"source": source, "protocol": protocol, "config": parse_json(canonical_json(CONFIG)), "model": model_body,
           "baseline": baseline, "predictions": predictions,
           "predictions_sha256": fingerprint(predictions), "manifests": manifests}
    return pre, platt, isotonic


def _roundtrip(path, obj):
    path.write_bytes(canonical_json(obj).encode("utf-8"))
    return parse_json(path.read_bytes().decode("utf-8"))


def _run_fixture(samples, records, outcomes):
    split = _split(samples)
    pre, platt, isotonic = _prepare(samples, records,
                                    {s.sample_id: outcomes[s.sample_id]
                                     for s in split.train + split.calibration}, split)
    # Native manifest bytes are committed/read back before opening any held labels.
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        manifests = {kind: verify_forecast_manifest(_roundtrip(d/f"{kind}.manifest.json", manifest))
                     for kind, manifest in pre["manifests"].items()}
        if canonical_json(manifests) != canonical_json(pre["manifests"]):
            raise ValueError("manifest roundtrip mismatch")
        times = {s.sample_id: s for s in split.test}
        observed_at = _utc(max(timestamp(s.label_end) for s in split.test) + timedelta(hours=4))
        observed = [{"target_id": s.sample_id,
                     "label": outcomes[s.sample_id] if s.label_available_at <= observed_at else None}
                    for s in sorted(split.test, key=lambda s: (target_start(s), s.sample_id))]
        observation_source = {"reconciled_at": observed_at, "targets": observed}
        observation_sha256 = fingerprint(observation_source)
        reconciliations, paths = {}, []
        for kind, manifest in manifests.items():
            rows = [{"target_id": r["target_id"], "label": None if r["label"] is None else
                     (_binary(r["label"]) if kind == "binary" else r["label"][0])}
                    for r in observed]
            observations = _roundtrip(d/f"{kind}.outcomes.json", {
                "reconciled_at": observed_at, "source_sha256": observation_sha256, "targets": rows})
            rec = _roundtrip(d/f"{kind}.reconciliation.json", reconcile_manifest(
                manifest, observations, block_length=CONFIG["bootstrap"]["block_length"],
                bootstrap_replicates=CONFIG["bootstrap"]["replicates"], seed=CONFIG["bootstrap"]["seed"]))
            receipt = verify_exploratory_receipt(rec["receipt"])
            path = d/f"{kind}.receipt.json"
            _roundtrip(path, receipt)
            paths.append(path)
            reconciliations[kind] = rec
        dashboard = summarize_receipts(read_receipts(paths))
        markdown = render_markdown(_roundtrip(d/"dashboard.json", dashboard))

    by_id = {r["target_id"]: r for r in pre["predictions"]}
    vectors = {r["target_id"]: r["label"] for r in observed if r["label"] is not None}
    matched = list(vectors)
    groups = [target_start(times[i])[:10] for i in matched]
    brier, metrics, losses = {}, {}, {}
    for arm in ("baseline", "candidate"):
        binary = {r["target_id"]: r[arm] for r in manifests["binary"]["targets"]}
        quantile = {r["target_id"]: r[arm] for r in manifests["quantile"]["targets"]}
        law = {i: pre["baseline"]["ensemble"] if arm == "baseline" else by_id[i]["candidate_ensemble"]
               for i in matched}
        brier[arm] = brier_decomposition([binary[i] for i in matched],
                                         [_binary(vectors[i]) for i in matched], bins=CONFIG["bins"])
        losses[arm] = [(binary[i]-_binary(vectors[i]))**2 for i in matched]
        metrics[arm] = {
            "wis": weighted_interval_score([quantile[i] for i in matched],
                                           [vectors[i][0] for i in matched], quantiles=CONFIG["quantiles"]),
            "crps": mean(empirical_crps([v[0] for v in law[i]], vectors[i][0]) for i in matched),
            "energy_score": mean(empirical_energy_score(law[i], vectors[i]) for i in matched),
        }
    bootstrap = paired_block_bootstrap(losses["candidate"], losses["baseline"], groups=groups,
                                       **CONFIG["bootstrap"])
    # Later synthetic evaluation covers every test ID after its declared
    # availability; this does NOT mutate the earlier UNKNOWN reconciliation.
    later_at = _utc(max(timestamp(s.label_available_at) for s in split.test))
    evaluation_rows = [(s.sample_id, by_id[s.sample_id]["raw"], _binary(outcomes[s.sample_id]))
                       for s in split.test]
    calibration = {"available_at": later_at, "cohort": "all test IDs; later synthetic snapshot",
                   "rows": evaluation_rows, "rows_sha256": fingerprint(evaluation_rows),
                   "platt": evaluate_calibration(split, evaluation_rows, platt, bins=CONFIG["bins"],
                                                 epsilon=CONFIG["epsilon"]),
                   "isotonic": evaluate_calibration(split, evaluation_rows, isotonic, bins=CONFIG["bins"],
                                                    epsilon=CONFIG["epsilon"])}
    body = {"version": "APE.P30SyntheticPipeline.v1", "synthetic_only": True,
            "formal_gates_advanced": False, "split": asdict(split), "split_sha256": split.digest,
            "pre_outcome": pre, "pre_outcome_sha256": fingerprint(pre),
            "observation_source": observation_source, "observation_source_sha256": observation_sha256,
            "reconciliations": reconciliations, "calibration": calibration,
            "matched_brier_decomposition": brier, "matched_continuous_scores": metrics,
            "matched_brier_bootstrap": bootstrap, "dashboard": dashboard,
            "dashboard_markdown": markdown,
            "limitations": ["Synthetic-only; no real data, blind custody, real timestamp, or live model.",
                            "Binary and continuous laws are separate illustrative forecasts.",
                            "Dashboard counts sum two receipts over overlapping cases; not independent sample size.",
                            "Later calibration diagnostics leave the original UNKNOWN snapshot unchanged."]}
    return {**body, "integration_sha256": fingerprint(body)}


def run_fixture():
    return _run_fixture(*synthetic_fixture())


if __name__ == "__main__":
    print(canonical_json(run_fixture()))
