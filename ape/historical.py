"""Explicit retrospective binary issuance and reconciliation; no native effects.

The caller supplies lawful data, actual or explicitly assumed availability,
and a single origin. Repeated origins are distinct historical experiments.
No wall-clock claim, production default, hidden data, or scheduler.
"""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from .calibration import fit_platt_calibrator
from .core import canonical_json, code_fingerprint, fingerprint, parse_json, timestamp
from .features import FeatureRecord, FeatureSpec, build_causal_features
from .logistic import fit_logistic, MAX_ROWS
from .prospective import seal_forecast_manifest, verify_forecast_manifest, reconcile_manifest
from .research_memory import verify_exploratory_receipt
from .validation import FeatureRevision, Sample, chronological_split, _utc

VERSION = "APE.HistoricalBinary.v1"
PROVENANCE_FIELDS = {"source_url", "license", "timezone", "availability_basis", "target_definition"}


def _fields(obj, fields):
    if type(obj) is not dict or set(obj) != set(fields):
        raise ValueError("unexpected historical fields")


def _binary(y):
    if y is not None and (type(y) is not int or y not in (0, 1)):
        raise ValueError("binary label must be 0, 1, or null")
    return y


def _rows(rows):
    seen, result = set(), []
    for row in rows:
        _fields(row, ("sample_id", "entity", "origin", "target_start", "label_end",
                      "label_available_at"))
        s = Sample(row["sample_id"], row["entity"], row["origin"], row["label_end"],
                   row["label_available_at"])
        start = _utc(row["target_start"])
        if s.sample_id in seen or not s.origin < start < s.label_end:
            raise ValueError("duplicate target or invalid horizon")
        seen.add(s.sample_id)
        result.append((s, start))
    return sorted(result, key=lambda item: (item[0].origin, item[0].sample_id))


def _labels(rows):
    result = {}
    for row in rows:
        _fields(row, ("target_id", "label", "available_at"))
        ident = row["target_id"]
        if type(ident) is not str or not ident or ident in result:
            raise ValueError("invalid or duplicate label ID")
        result[ident] = (_binary(row["label"]), _utc(row["available_at"]))
    return result


def _config(config):
    _fields(config, ("origin", "calibration_start", "horizon_seconds", "spec",
                     "shared_entities", "penalty", "epsilon"))
    c = dict(config)
    c["origin"], c["calibration_start"] = _utc(c["origin"]), _utc(c["calibration_start"])
    if c["calibration_start"] >= c["origin"]:
        raise ValueError("calibration must precede issuance")
    if type(c["horizon_seconds"]) is not int or c["horizon_seconds"] <= 0:
        raise ValueError("invalid registered horizon")
    if type(c["penalty"]) not in (int, float) or not 1e-6 <= c["penalty"] <= 1000:
        raise ValueError("invalid penalty")
    if type(c["epsilon"]) not in (int, float) or not 1e-12 <= c["epsilon"] < .5:
        raise ValueError("invalid log-loss epsilon")
    if not isinstance(c["spec"], list) or not 1 <= len(c["spec"]) <= 32:
        raise ValueError("one to 32 feature specs required")
    spec = tuple(FeatureSpec(**s) for s in c["spec"])
    if len({s.name for s in spec}) != len(spec):
        raise ValueError("duplicate feature names")
    if type(c["shared_entities"]) is not list:
        raise ValueError("explicit shared entity list required")
    c["spec"] = [asdict(s) for s in spec]
    return c, spec


def issue(config, provenance, samples, records, labels):
    """Issue exactly one historical origin; never read a target outcome into fit.

    A prior sample enters fit only with a known, matching availability before
    the raw next partition origin. Missing features or labels are explicit.
    """
    c, spec = _config(config)
    _fields(provenance, PROVENANCE_FIELDS)
    if any(type(v) is not str or not v.strip() for v in provenance.values()):
        raise ValueError("nonempty provenance declarations required")
    all_rows, label_map = _rows(samples), _labels(labels)
    origin = c["origin"]
    chosen = [(s, start) for s, start in all_rows if s.origin <= origin]
    if not chosen or not any(s.origin == origin for s, _ in chosen):
        raise ValueError("no targets at the requested origin")
    for s, _ in chosen:
        if (timestamp(s.label_end) - timestamp(s.origin)).total_seconds() != c["horizon_seconds"]:
            raise ValueError("sample horizon differs from registered horizon")
    # Records after issuance are deliberately outside this commitment.
    catalog = []
    for row in records:
        _fields(row, ("revision", "value"))
        rev = FeatureRevision(**row["revision"])
        if rev.available_at <= origin:
            catalog.append(FeatureRecord(rev, row["value"]))
    by_revision = {r.revision: r.value for r in catalog}
    # Held label publication metadata is not yet observable as-of origin.
    # Substitute the end time in the internal split's irrelevant target
    # metadata only; reconciliation uses actual observation release times.
    raw = [s if s.origin < origin else Sample(s.sample_id, s.entity, s.origin,
            s.label_end, s.label_end) for s, _ in chosen]
    train_raw = [s for s in raw if s.origin < c["calibration_start"]]
    cal_raw = [s for s in raw if c["calibration_start"] <= s.origin < origin]
    targets = [s for s in raw if s.origin == origin]
    if not train_raw or not cal_raw:
        raise ValueError("train, calibration and target origins required")
    # Fix boundaries using all metadata, not only samples with visible labels.
    cal_cutoff = cal_raw[0].origin
    excluded, rows, fit_labels = [], {}, {}
    for s in raw:
        if s.origin < origin:
            cutoff = cal_cutoff if s.origin < c["calibration_start"] else origin
            lab = label_map.get(s.sample_id)
            if s.label_available_at >= cutoff or lab is None or lab[0] is None:
                excluded.append({"target_id": s.sample_id, "reason": "LABEL_NOT_AVAILABLE"})
                continue
            if lab[1] != s.label_available_at:
                raise ValueError("label availability disagrees with sample metadata")
            fit_labels[s.sample_id] = lab[0]
        feats, used, digest = build_causal_features(s, catalog, spec,
                         shared_entities=tuple(c["shared_entities"]), missing="none")
        if any(feats[name.name] is None for name in spec):
            excluded.append({"target_id": s.sample_id, "reason": "FEATURE_UNAVAILABLE"})
            fit_labels.pop(s.sample_id, None)
            continue
        rows[s.sample_id] = {"values": [feats[n.name] for n in spec],
                             "lineage_sha256": digest,
                             "used": [{"revision": asdict(r), "value": by_revision[r]} for r in used]}
    train = [s for s in train_raw if s.sample_id in rows]
    cal = [s for s in cal_raw if s.sample_id in rows]
    t = [s for s in targets if s.sample_id in rows]
    starts = {s.sample_id: start for s, start in chosen}
    # Exact chronological split again on admitted records. The stricter raw
    # boundary above remains enforced even if excluded rows are removed.
    if not train:
        for s in t:
            excluded.append({"target_id": s.sample_id, "reason": "NO_ADMITTED_TRAIN_LABEL"})
        t = []
    baseline = (sum(fit_labels[s.sample_id] for s in train) + 1) / (len(train) + 2) if train else None
    model, calibrator, fallback = None, None, None
    if not train or not cal or not t:
        fallback = "INSUFFICIENT_ADMITTED_TRAIN_CAL_OR_TARGETS"
    elif len(train) > MAX_ROWS or len(cal) > MAX_ROWS:
        fallback = "EXISTING_MODEL_ROW_BOUND"
    elif len({fit_labels[s.sample_id] for s in train}) < 2:
        fallback = "SINGLE_CLASS_TRAIN"
    elif any(len({rows[s.sample_id]["values"][j] for s in train}) < 2 for j in range(len(spec))):
        fallback = "CONSTANT_TRAIN_FEATURE"
    else:
        split = chronological_split(train + cal + t, calibration_start=c["calibration_start"],
                                    test_start=origin)
        model = fit_logistic([rows[s.sample_id]["values"] for s in split.train],
                             [fit_labels[s.sample_id] for s in split.train], penalty=c["penalty"])
        if len({fit_labels[s.sample_id] for s in split.calibration}) == 2:
            calibrator = fit_platt_calibrator(split, [(s.sample_id,
                         model.predict(rows[s.sample_id]["values"]), fit_labels[s.sample_id])
                         for s in split.calibration], epsilon=c["epsilon"], penalty=c["penalty"])
        else:
            fallback = "UNCALIBRATED_SINGLE_CLASS_CAL"
    predictions = []
    for s in t:
        p = model.predict(rows[s.sample_id]["values"]) if model else baseline
        if calibrator:
            p = calibrator.predict(p)
        predictions.append({"target_id": s.sample_id, "target_start": starts[s.sample_id],
                            "target_end": s.label_end, "baseline": baseline, "candidate": p})
    # Do not bind full future snapshots or target label availability to the
    # issuance digest. Source commitment is to used values and fit labels.
    source = {"provenance": provenance, "fit_labels": fit_labels,
              "fit_sample_metadata": [asdict(s) for s in train + cal],
              "features": rows}
    model_body = {"version": VERSION, "logistic": asdict(model) if model else None,
                  "calibration": asdict(calibrator) if calibrator else None,
                  "fallback": fallback, "baseline": baseline}
    protocol = {"version": VERSION, "kind": "binary", "config": c,
                "target_definition": provenance["target_definition"],
                "limitation": "historical simulation; no independent time or custody evidence"}
    refs = {"protocol_sha256": fingerprint(protocol), "config_sha256": fingerprint(c),
            "source_sha256": fingerprint(source), "model_sha256": fingerprint(model_body),
            "baseline_sha256": fingerprint({"method": "beta(1,1) posterior mean", "p": baseline}),
            "code_sha256": code_fingerprint()}
    manifest = seal_forecast_manifest({**refs, "kind": "binary", "cutoff": origin,
                  "issued_at": origin, "epsilon": c["epsilon"],
                  "formal_gate_advanced": False, "targets": predictions}) if predictions else None
    body = {"version": VERSION, "protocol": protocol, "source": source, "model": model_body,
            "manifest": manifest, "excluded": excluded, "requested_target_count": len(targets),
            "forecast_target_count": len(predictions),
            "uncertainty": "Bernoulli predictive distribution; no parameter interval asserted",
            "formal_gate_advanced": False}
    return {**parse_json(canonical_json(body)), "issuance_sha256": fingerprint(body)}


def reconcile(issuance, observations, *, reconciled_at):
    """Reconcile only committed predictions, explicit unavailable outcomes null."""
    body = {k: v for k, v in issuance.items() if k != "issuance_sha256"}
    if (issuance.get("version") != VERSION or issuance.get("issuance_sha256") != fingerprint(body)
            or issuance.get("formal_gate_advanced") is not False):
        raise ValueError("historical issuance mismatch")
    if issuance["manifest"] is None:
        raise ValueError("no forecast targets; do not score abstentions")
    manifest = verify_forecast_manifest(issuance["manifest"])
    for name in ("protocol", "source", "model"):
        if manifest[name + "_sha256"] != fingerprint(issuance[name]):
            raise ValueError("historical manifest reference mismatch")
    if (manifest["config_sha256"] != fingerprint(issuance["protocol"]["config"])
            or manifest["baseline_sha256"] != fingerprint({
                "method": "beta(1,1) posterior mean", "p": issuance["model"]["baseline"]})):
        raise ValueError("historical config or baseline mismatch")
    cutoff = _utc(reconciled_at)
    label_map = _labels(observations)
    targets = []
    for row in manifest["targets"]:
        ident = row["target_id"]
        lab = label_map.get(ident)
        if lab is not None and timestamp(lab[1]) < timestamp(row["target_end"]):
            raise ValueError("label available before target end")
        targets.append({"target_id": ident, "label": lab[0] if lab and lab[1] <= cutoff else None})
    target_ids = {r["target_id"] for r in targets}
    available = [{"target_id": ident, "label": lab[0], "available_at": lab[1]}
                 for ident, lab in sorted(label_map.items())
                 if lab[1] <= cutoff and ident in target_ids]
    result = reconcile_manifest(manifest, {"reconciled_at": cutoff,
                  "source_sha256": fingerprint(available), "targets": targets})
    verify_exploratory_receipt(result["receipt"])
    historical = {"version": "APE.HistoricalReconciliation.v1",
                  "evidence_lane": "HISTORICAL_ONLY",
                  "issuance_sha256": issuance["issuance_sha256"],
                  "native_reconciliation": result,
                  "formal_gate_advanced": False}
    return {**historical, "historical_sha256": fingerprint(historical)}


def write_once(path, value):
    """Canonical immutable local artifact: identical repeat is a readback."""
    path = Path(path)
    data = canonical_json(value).encode("utf-8")
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError("conflicting artifact already exists")
    if path.read_bytes() != data:
        raise ValueError("artifact readback mismatch")
    return sha256(data).hexdigest()


def summarize(reconciliations):
    """Counts one snapshot per manifest, exact repeats idempotent.

    Conflicting or later snapshots must be selected explicitly by the caller,
    not summed as independent evidence. No pooled significance claim.
    """
    from .dashboard import summarize_receipts
    unique = {}
    issuances = {}
    for wrapper in reconciliations:
        _fields(wrapper, ("version", "evidence_lane", "issuance_sha256",
                          "native_reconciliation", "formal_gate_advanced", "historical_sha256"))
        outer = {k: v for k, v in wrapper.items() if k != "historical_sha256"}
        if (wrapper["version"] != "APE.HistoricalReconciliation.v1"
                or wrapper["evidence_lane"] != "HISTORICAL_ONLY"
                or wrapper["formal_gate_advanced"] is not False
                or wrapper["historical_sha256"] != fingerprint(outer)):
            raise ValueError("historical wrapper mismatch")
        issuance_id = wrapper["issuance_sha256"]
        if (type(issuance_id) is not str or len(issuance_id) != 64
                or any(c not in "0123456789abcdef" for c in issuance_id)):
            raise ValueError("invalid historical issuance reference")
        item = wrapper["native_reconciliation"]
        body = {k: v for k, v in item.items() if k != "reconciliation_sha256"}
        if (item.get("version") != "APE.ProspectiveReconciliation.v1"
                or fingerprint(body) != item.get("reconciliation_sha256")
                or item.get("formal_gate_advanced") is not False):
            raise ValueError("reconciliation digest mismatch")
        receipt = verify_exploratory_receipt(item["receipt"])
        if (receipt["source_sha256"] != fingerprint({k: v for k, v in body.items() if k != "receipt"})
                or receipt["paired_count"] != item["resolved_count"]):
            raise ValueError("reconciliation receipt reference mismatch")
        ident = item["manifest_sha256"]
        if issuance_id in issuances and issuances[issuance_id] != ident:
            raise ValueError("conflicting manifests for the same issuance")
        issuances[issuance_id] = ident
        if ident in unique and unique[ident][0] != wrapper["historical_sha256"]:
            raise ValueError("conflicting snapshots for the same manifest")
        unique[ident] = (wrapper["historical_sha256"], receipt)
    dashboard = summarize_receipts([value[1] for _, value in sorted(unique.items())])
    report = {"version": "APE.HistoricalSummary.v1", "evidence_lane": "HISTORICAL_ONLY",
              "native_dashboard": dashboard,
              "historical_sha256s": sorted(value[0] for value in unique.values()),
              "limitations": "Native v1 receipt disposition is internal; no prospective evidence. Counts are not independent.",
              "formal_gate_advanced": False}
    return {**report, "summary_sha256": fingerprint(report)}
