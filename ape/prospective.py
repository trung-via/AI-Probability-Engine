"""Prospective M10/M11 pure contracts; content integrity is not time evidence.

Seal a payload with kind, cutoff, issued_at, six *_sha256 references,
formal_gate_advanced=False, targets (target_id, target_start, target_end,
baseline, candidate), and epsilon (binary) or quantiles (quantile).
Reconcile against {reconciled_at, source_sha256, targets}, containing exactly
one {target_id, label} per committed target, including explicit nulls.
Return a separately fingerprinted reconciliation with a dashboard-compatible
exploratory receipt. Caller retains the original manifest/observations and
independent time evidence; this module does not write a ledger, prove source
provenance or authorize a gate.
"""
from .core import canonical_json, fingerprint, finite_number, timestamp
from .mathematics import (binary_brier, binary_log_loss, paired_block_bootstrap,
                          quantile_forecast_metrics, weighted_interval_score)
from .research_memory import seal_exploratory_receipt, verify_exploratory_receipt

MAX_TARGETS = 10_000
MAX_QUANTILES = 31
_VERSION = "APE.ProspectiveManifest.v1"
_DIGEST_FIELDS = ("protocol_sha256", "model_sha256", "baseline_sha256",
                  "code_sha256", "config_sha256", "source_sha256")


def _fields(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        raise ValueError("unexpected prospective contract fields")


def _digest(value):
    if (type(value) is not str or len(value) != 64
            or any(c not in "0123456789abcdef" for c in value)):
        raise ValueError("invalid prospective SHA-256 reference")


def _utc(value):
    if type(value) is not str or not value.endswith(("Z", "+00:00")):
        raise ValueError("UTC RFC3339 timestamp required")
    parsed = timestamp(value)
    return parsed, parsed.isoformat().replace("+00:00", "Z")


def _number(value):
    if not finite_number(value) or float(value) != value:
        raise ValueError("exact finite binary64 number required")
    return 0.0 if value == 0 else float(value)


def _probability(value):
    value = _number(value)
    if not 0 <= value <= 1:
        raise ValueError("probability outside [0,1]")
    return value


def _targets(value):
    if type(value) is not list or not 1 <= len(value) <= MAX_TARGETS:
        raise ValueError("bounded nonempty target list required")
    return value


def _target_id(value):
    if type(value) is not str or not value.strip() or len(value) > 256:
        raise ValueError("bounded nonempty target ID required")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("target ID must be valid Unicode") from exc
    return value


def _quantiles(value):
    if type(value) is not list or not 2 <= len(value) <= MAX_QUANTILES:
        raise ValueError("bounded list of quantile levels required")
    levels = [_number(q) for q in value]
    if not all(0 < q < 1 for q in levels) or any(a >= b for a, b in zip(levels, levels[1:])):
        raise ValueError("quantile levels must strictly increase inside (0,1)")
    return levels


def _vector(value, levels):
    if type(value) is not list or len(value) != len(levels):
        raise ValueError("forecast must match quantile levels")
    vector = [_number(v) for v in value]
    if any(a > b for a, b in zip(vector, vector[1:])):
        raise ValueError("crossing quantile predictions")
    return vector


def seal_forecast_manifest(payload):
    """Return a detached, canonical commitment; no external timestamp claim."""
    if type(payload) is not dict or payload.get("kind") not in ("binary", "quantile"):
        raise ValueError("unsupported prospective score family")
    kind = payload["kind"]
    shape = "epsilon" if kind == "binary" else "quantiles"
    _fields(payload, (*_DIGEST_FIELDS, "kind", "cutoff", "issued_at", "targets",
                      "formal_gate_advanced", shape))
    for key in _DIGEST_FIELDS:
        _digest(payload[key])
    if payload["formal_gate_advanced"] is not False:
        raise ValueError("prospective exploration cannot advance a formal gate")
    cutoff, cutoff_text = _utc(payload["cutoff"])
    issued, issued_text = _utc(payload["issued_at"])
    if cutoff > issued:
        raise ValueError("prediction issued before cutoff")
    if kind == "binary":
        epsilon = _number(payload["epsilon"])
        if not 0 < epsilon < .5 or 1.0 - epsilon == 1.0:
            raise ValueError("invalid log-loss clipping")
        shape_value = epsilon
    else:
        shape_value = _quantiles(payload["quantiles"])

    targets = []
    seen = set()
    for row in _targets(payload["targets"]):
        _fields(row, ("target_id", "target_start", "target_end", "baseline", "candidate"))
        ident = _target_id(row["target_id"])
        if ident in seen:
            raise ValueError("duplicate forecast target ID")
        seen.add(ident)
        start, start_text = _utc(row["target_start"])
        end, end_text = _utc(row["target_end"])
        if not issued < start < end:
            raise ValueError("forecast must precede each nonempty target interval")
        predictions = {arm: (_probability(row[arm]) if kind == "binary" else
                             _vector(row[arm], shape_value)) for arm in ("baseline", "candidate")}
        targets.append((start, {"target_id": ident, "target_start": start_text,
                                "target_end": end_text, **predictions}))
    targets.sort(key=lambda item: (item[0], item[1]["target_id"]))
    body = {**payload, "version": _VERSION, "cutoff": cutoff_text, "issued_at": issued_text,
            shape: shape_value, "targets": [row for _, row in targets]}
    return {**body, "manifest_sha256": fingerprint(body)}


def verify_forecast_manifest(manifest):
    """Rebuild and verify exact canonical content, rather than trust a digest field."""
    if type(manifest) is not dict or manifest.get("version") != _VERSION:
        raise ValueError("unsupported prospective manifest")
    _digest(manifest.get("manifest_sha256"))
    body = {k: v for k, v in manifest.items() if k not in ("version", "manifest_sha256")}
    rebuilt = seal_forecast_manifest(body)
    if canonical_json(manifest) != canonical_json(rebuilt):
        raise ValueError("prospective manifest content or digest mismatch")
    return rebuilt


def _wis_indices(levels):
    """Select only supplied symmetric levels (binary64 convention of WIS)."""
    if .5 not in levels:
        return []
    pairs = {}
    for i, q in enumerate(levels):
        upper = 1.0 - q
        # Rounded complements can collide; retain one deterministic lower
        # level per upper, and never pair a level with the median itself.
        if q < .5 < upper and upper in levels:
            pairs.setdefault(upper, i)
    return sorted([*pairs.values(), levels.index(.5),
                   *(levels.index(upper) for upper in pairs)]) if pairs else []


def reconcile_manifest(manifest, outcomes, *, block_length=None, bootstrap_replicates=2000, seed=None):
    """Recompute scores on exact resolved matches only; no labels are imputed.

    Optional bootstrap resamples chronologically ordered UTC target-start dates,
    with caller-declared block length/seed. Insufficient observed date groups
    (or an entirely unknown committed date) leave the interval null. Declare
    the settings in the original config; retrospective changes are exploratory.
    Full-grid pinball/coverage/width use all committed levels. WIS uses only
    the symmetric median/paired subset, and resolved reconciliation cannot
    emit a v1 receipt if that subset is absent (v1 requires a numeric WIS).
    """
    manifest = verify_forecast_manifest(manifest)
    _fields(outcomes, ("reconciled_at", "source_sha256", "targets"))
    reconciled_at, reconciled_text = _utc(outcomes["reconciled_at"])
    _digest(outcomes["source_sha256"])
    targets = manifest["targets"]
    if reconciled_at <= max(_utc(row["target_end"])[0] for row in targets):
        raise ValueError("reconciliation must follow the last target end")
    if type(bootstrap_replicates) is not int or not 2 <= bootstrap_replicates <= 10_000:
        raise ValueError("invalid bootstrap replicates")
    if (block_length is not None and (type(block_length) is not int or block_length < 1
            or type(seed) is not int or not 0 <= seed < 2**64)
            or block_length is None and seed is not None):
        raise ValueError("bootstrap requires positive block length and explicit seed")
    ids = {row["target_id"] for row in targets}
    labels = {}
    kind = manifest["kind"]
    for row in _targets(outcomes["targets"]):
        _fields(row, ("target_id", "label"))
        ident = _target_id(row["target_id"])
        if ident not in ids or ident in labels:
            raise ValueError("unexpected or duplicate outcome target ID")
        label = row["label"]
        if label is not None:
            if kind == "binary":
                if type(label) is not int or label not in (0, 1):
                    raise ValueError("binary outcome must be 0, 1, or null")
            else:
                label = _number(label)
        labels[ident] = label
    if labels.keys() != ids:
        raise ValueError("explicit outcome row required for every target (use null if unknown)")
    resolved = [(row, labels[row["target_id"]]) for row in targets
                if labels[row["target_id"]] is not None]
    groups = [row["target_start"][:10] for row, _ in resolved]
    all_dates = {row["target_start"][:10] for row in targets}
    normalized_outcomes = {"source_sha256": outcomes["source_sha256"],
                           "reconciled_at": reconciled_text,
                           "targets": [{"target_id": row["target_id"], "label": labels[row["target_id"]]}
                                       for row in targets]}
    outcome_sha = fingerprint(normalized_outcomes)
    n = len(resolved)
    scores, interval, adverse = None, None, 0
    wis_indices = _wis_indices(manifest["quantiles"]) if kind == "quantile" else []
    wis_grid = [manifest["quantiles"][i] for i in wis_indices] if kind == "quantile" else None
    if n:
        if kind == "quantile" and not wis_indices:
            raise ValueError("resolved quantile reconciliation requires a symmetric central pair plus median for v1 WIS")
        scores, losses = {}, {}
        y = [label for _, label in resolved]
        for arm in ("baseline", "candidate"):
            p = [row[arm] for row, _ in resolved]
            if kind == "binary":
                scores[arm] = {"brier": binary_brier(p, y),
                               "log_loss": binary_log_loss(p, y, epsilon=manifest["epsilon"])}
                losses[arm] = [binary_brier([v], [label]) for v, label in zip(p, y)]
            else:
                metrics = quantile_forecast_metrics(p, y, quantiles=manifest["quantiles"])
                scores[arm] = {k: metrics[k] for k in ("mean_pinball", "outer_interval_coverage",
                                                       "outer_interval_mean_width")}
                scores[arm]["wis"] = weighted_interval_score([[row[i] for i in wis_indices] for row in p],
                                                               y, quantiles=wis_grid)
                losses[arm] = [quantile_forecast_metrics([v], [label], quantiles=manifest["quantiles"])["mean_pinball"]
                               for v, label in zip(p, y)]
        adverse = sum(c > b for c, b in zip(losses["candidate"], losses["baseline"]))
        if block_length is not None and set(groups) == all_dates and len(all_dates) >= 2 * block_length:
            boot = paired_block_bootstrap(losses["candidate"], losses["baseline"],
                                          block_length=block_length, replicates=bootstrap_replicates,
                                          seed=seed, groups=groups)
            interval = list(boot["loss_difference_ci95"])
    # Bind the exact committed inputs, resolved outcomes and scoring options
    # inside the existing receipt's provenance slot, not a new schema.
    body = {"version": "APE.ProspectiveReconciliation.v1",
            "manifest_sha256": manifest["manifest_sha256"],
            "forecast_source_sha256": manifest["source_sha256"],
            "outcomes_sha256": outcome_sha, "outcomes": normalized_outcomes,
            "unknown_count": len(targets) - n, "resolved_count": n,
            "wis_quantiles": wis_grid,
            "bootstrap": {"block_length": block_length, "replicates": bootstrap_replicates,
                          "seed": seed, "groups": len(set(groups)),
                          "interval_computed": interval is not None},
            "formal_gate_advanced": False}
    references = {k: manifest[k] for k in ("protocol_sha256", "baseline_sha256", "model_sha256")}
    receipt = verify_exploratory_receipt(seal_exploratory_receipt({
        **references, "kind": kind, "source_sha256": fingerprint(body), "scores": scores,
        "paired_count": n, "adverse_count": adverse, "trial_count": 1,
        "paired_bootstrap_ci": interval, "disposition": "PROSPECTIVE_PILOT_ACCUMULATING",
        "formal_gate_advanced": False,
    }))
    body = {**body, "receipt": receipt}
    return {**body, "reconciliation_sha256": fingerprint(body)}
