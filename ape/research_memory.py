"""Append-only R1 experiment registration and deterministic evidence."""
import math
import sqlite3
from contextlib import closing
from datetime import date
from .core import check, canonical_json, fingerprint, code_fingerprint, parse_json, timestamp, finite_number
from .data import verify_dataset
from .mathematics import brier_skill

class Registry:
    def __init__(self, path):
        self.path = str(path)
        with closing(self._connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS experiments (research_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS runs (research_id TEXT PRIMARY KEY REFERENCES experiments(research_id), fingerprint TEXT NOT NULL, report TEXT NOT NULL)")

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def register(self, spec, manifest, dataset_path):
        check("experiment", spec)
        check("dataset", manifest)
        verification = verify_dataset(manifest, dataset_path)
        if spec["dataset_sha256"] != manifest["sha256"]:
            raise ValueError("experiment dataset mismatch")
        if manifest["license_status"] not in ("SYNTHETIC", "VERIFIED"):
            raise ValueError("dataset usage not authorized")
        if timestamp(manifest["cutoff"]) > timestamp(spec["cutoff"]):
            raise ValueError("dataset cutoff after research cutoff")
        if spec["code_sha256"] != code_fingerprint():
            raise ValueError("runtime code fingerprint mismatch")
        payload = {"spec": spec, "manifest": manifest, "verification": verification}
        digest = fingerprint(payload)
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT fingerprint FROM experiments WHERE research_id=?", (spec["research_id"],)).fetchone()
            if row is not None and row[0] != digest:
                raise ValueError("research ID already registered with different content")
            if row is None:
                conn.execute("INSERT INTO experiments VALUES (?, ?, ?)", (spec["research_id"], digest, canonical_json(payload)))
        return digest

    def run(self, research_id):
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT fingerprint, payload FROM experiments WHERE research_id=?", (research_id,)).fetchone()
            if row is None:
                raise ValueError("unknown research ID")
            payload = parse_json(row[1])
            if fingerprint(payload) != row[0]:
                raise ValueError("stored experiment fingerprint mismatch")
            if payload["spec"]["code_sha256"] != code_fingerprint():
                raise ValueError("runtime changed since registration")
            body = {"research_id": research_id, "experiment_fingerprint": row[0],
                    "dataset_sha256": payload["verification"]["sha256"],
                    "rows_verified_at_registration": payload["verification"]["rows"],
                    "code_sha256": payload["spec"]["code_sha256"],
                    "status": "METADATA_VERIFIED",
                    "limitations": ["No model training, forecasting, or independent validation performed."]}
            report = {**body, "evidence_sha256": fingerprint(body)}
            previous = conn.execute("SELECT report FROM runs WHERE research_id=?", (research_id,)).fetchone()
            if previous is not None and parse_json(previous[0]) != report:
                raise ValueError("existing run differs")
            if previous is None:
                conn.execute("INSERT INTO runs VALUES (?, ?, ?)", (research_id, report["evidence_sha256"], canonical_json(report)))
        return report

    def report(self, research_id):
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT fingerprint, report FROM runs WHERE research_id=?", (research_id,)).fetchone()
        if row is None:
            raise ValueError("no run evidence")
        result = parse_json(row[1])
        body = {k: v for k, v in result.items() if k != "evidence_sha256"}
        if result["evidence_sha256"] != row[0] or fingerprint(body) != row[0]:
            raise ValueError("stored evidence fingerprint mismatch")
        return result


def summarize_public_binary_cohorts(series, cohorts):
    """Bind aggregate retrospective cohorts; never fit, certify or update a model."""
    def fields(value, expected):
        if (type(value) is not dict or any(type(key) is not str for key in value)
                or set(value) != set(expected.split())):
            raise ValueError("unexpected aggregate fields")

    def digest(value):
        if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("invalid evidence or series digest")

    def dates(value):
        if type(value) is not list or len(value) != 2:
            raise ValueError("expected two ISO dates")
        if any(type(v) is not str or date.fromisoformat(v).isoformat() != v for v in value):
            raise ValueError("noncanonical cohort date")
        if value[0] > value[1]:
            raise ValueError("reversed cohort dates")

    def bounded(value, low, high):
        if not finite_number(value) or not low <= value <= high:
            raise ValueError("invalid score or interval")

    def normalize_zero(value):
        return 0.0 if type(value) is float and value == 0.0 else value

    def interval(value, low, high):
        if type(value) is not list or len(value) != 2:
            raise ValueError("expected two uncertainty endpoints")
        for bound in value:
            bounded(bound, low, high)
        if value[0] > value[1]:
            raise ValueError("reversed uncertainty interval")

    fields(series, "model_sha256 target_sha256 predictors_sha256 primary_baseline_sha256 "
           "constant_baseline_sha256 uncertainty_sha256 epsilon")
    for key, value in series.items():
        if key != "epsilon":
            digest(value)
    if len({series[k] for k in ("model_sha256", "primary_baseline_sha256",
                                "constant_baseline_sha256")}) != 3:
        raise ValueError("model and comparator digests must be distinct")
    epsilon = series["epsilon"]
    if not finite_number(epsilon) or not 0 < epsilon < .5 or 1.0 - epsilon == 1.0:
        raise ValueError("invalid log-loss clipping")
    cap = max(-math.log(epsilon), -math.log1p(-(1.0 - epsilon)))
    series_sha256 = fingerprint(series)
    if type(cohorts) is not list or not 1 <= len(cohorts) <= 366:
        raise ValueError("bounded ordered cohort list required")
    rows = []
    previous = None
    for cohort in cohorts:
        fields(cohort, "series_sha256 source_sha256 evidence_sha256 requested observed coverage n events "
               "scores primary_intervals adverse_vs_primary")
        if cohort["series_sha256"] != series_sha256:
            raise ValueError("mixed series or mismatched series digest")
        for key in ("source_sha256", "evidence_sha256"):
            digest(cohort[key])
        requested, observed = cohort["requested"], cohort["observed"]
        dates(requested)
        dates(observed)
        if not requested[0] <= observed[0] <= observed[1] <= requested[1]:
            raise ValueError("observed dates outside request")
        if previous is not None and (requested[0] <= previous[0] or observed[0] <= previous[1]):
            raise ValueError("overlapping or out-of-order cohorts")
        previous = requested[1], observed[1]
        if type(cohort["coverage"]) is not str or cohort["coverage"] not in ("COMPLETE_DECLARED", "PARTIAL"):
            raise ValueError("explicit declared coverage required")
        n, events = cohort["n"], cohort["events"]
        if type(n) is not int or n <= 0 or type(events) is not int or not 0 <= events <= n:
            raise ValueError("invalid observation/event count")

        scores = cohort["scores"]
        fields(scores, "model primary constant")
        for losses in scores.values():
            fields(losses, "brier log_loss")
            bounded(losses["brier"], 0, 1)
            bounded(losses["log_loss"], 0, cap)
        counts = cohort["adverse_vs_primary"]
        fields(counts, "brier log_loss")
        if any(type(v) is not int or not 0 <= v <= n for v in counts.values()):
            raise ValueError("invalid adverse count")
        intervals = cohort["primary_intervals"]
        fields(intervals, "brier_skill log_loss_difference")
        if scores["primary"]["brier"] == 0:
            if intervals["brier_skill"] is not None:
                raise ValueError("relative Brier skill undefined for zero comparator loss")
        elif intervals["brier_skill"] is not None:
            interval(intervals["brier_skill"], -math.inf, 1)
        if intervals["log_loss_difference"] is not None:
            interval(intervals["log_loss_difference"], -cap, cap)

        # Rebuild only the validated numeric leaves; keep caller objects and
        # the source/evidence digests untouched.
        scores = {name: {key: normalize_zero(value) for key, value in losses.items()}
                  for name, losses in scores.items()}
        intervals = {name: None if interval is None else [normalize_zero(value) for value in interval]
                     for name, interval in intervals.items()}
        normalized = dict(cohort, scores=scores, primary_intervals=intervals)

        def versus(baseline):
            relative = brier_skill(scores["model"]["brier"], baseline["brier"]) if baseline["brier"] else None
            if relative is not None and not finite_number(relative):
                raise ValueError("nonfinite relative Brier skill")
            return {"brier_skill": normalize_zero(relative),
                    "log_loss_difference": normalize_zero(scores["model"]["log_loss"] - baseline["log_loss"])}

        rows.append({"cohort_sha256": fingerprint(normalized),
                     "aggregate": parse_json(canonical_json(normalized)),
                     "vs_primary": versus(scores["primary"]),
                     "vs_constant_descriptive_only": versus(scores["constant"])})
    body = {"version": "APE.PublicBinaryCohorts.v1", "evidence_type": "PUBLIC_RETROSPECTIVE_AGGREGATES_UNVERIFIED",
            "series_sha256": series_sha256, "cohorts": rows}
    return {**body, "summary_sha256": fingerprint(body)}


_EXPLORATORY_DISPOSITIONS = frozenset({
    "PROMISING_EXPLORATORY", "PROMISING_UNCERTAIN", "RETAIN_BASE_STOP",
    "REJECT_TRANSFER", "INSUFFICIENT_DATA", "PROSPECTIVE_PILOT_ACCUMULATING",
})


def seal_exploratory_receipt(payload):
    """Normalize, validate and fingerprint an exploratory aggregate (not a gate).

    Scores are matched baseline/candidate metrics. The optional paired bootstrap
    interval is for candidate minus baseline mean Brier or mean pinball loss
    (negative favors the candidate); null explicitly means unavailable. Trial
    count refers to attempted hypotheses, not forecast pairs. Zero paired rows
    can record incomplete/accumulating evidence with null scores and interval.
    Digests bind supplied references, not proof of their provenance or time.
    """
    def fields(value, required):
        if (type(value) is not dict or any(type(key) is not str for key in value)
                or set(value) != set(required.split())):
            raise ValueError("unexpected exploratory receipt fields")

    def digest(value):
        if (type(value) is not str or len(value) != 64
                or any(c not in "0123456789abcdef" for c in value)):
            raise ValueError("invalid exploratory digest")

    def number(value, low=-math.inf, high=math.inf):
        if not finite_number(value) or not low <= value <= high:
            raise ValueError("invalid exploratory score or interval")
        return 0.0 if type(value) is float and value == 0.0 else value

    fields(payload, "kind protocol_sha256 source_sha256 model_sha256 baseline_sha256 "
           "scores paired_bootstrap_ci paired_count adverse_count trial_count "
           "disposition formal_gate_advanced")
    for key in ("protocol_sha256", "source_sha256", "model_sha256", "baseline_sha256"):
        digest(payload[key])
    kind = payload["kind"]
    if type(kind) is not str or kind not in ("binary", "quantile"):
        raise ValueError("unknown exploratory score family")
    disposition = payload["disposition"]
    if type(disposition) is not str or disposition not in _EXPLORATORY_DISPOSITIONS:
        raise ValueError("invalid exploratory disposition")
    if payload["formal_gate_advanced"] is not False:
        raise ValueError("exploratory receipts cannot advance formal gates")
    paired, adverse, trials = (payload[k] for k in ("paired_count", "adverse_count", "trial_count"))
    if (any(type(v) is not int or v < 0 for v in (paired, adverse, trials))
            or adverse > paired or (paired and not trials)):
        raise ValueError("invalid exploratory counts")
    scores, interval = payload["scores"], payload["paired_bootstrap_ci"]
    if not paired:
        if (scores is not None or interval is not None
                or disposition not in ("INSUFFICIENT_DATA", "PROSPECTIVE_PILOT_ACCUMULATING")):
            raise ValueError("empty paired evidence must remain explicitly unscored")
    else:
        fields(scores, "baseline candidate")
        metric_fields = ("brier log_loss" if kind == "binary" else
                         "mean_pinball wis outer_interval_coverage outer_interval_mean_width")
        if kind == "binary" and type(scores["baseline"]) is dict and "ece" in scores["baseline"]:
            metric_fields += " ece"
        for arm in scores.values():
            fields(arm, metric_fields)
        bounded = {"brier", "ece", "outer_interval_coverage"}
        scores = {arm: {key: number(value, 0, 1 if key in bounded else math.inf)
                        for key, value in metrics.items()}
                  for arm, metrics in scores.items()}
        if interval is not None:
            if type(interval) is not list or len(interval) != 2:
                raise ValueError("paired interval must have two endpoints or be null")
            interval = [number(v, -1, 1) if kind == "binary" else number(v) for v in interval]
            if interval[0] > interval[1]:
                raise ValueError("reversed paired interval")
    body = {"version": "APE.ExploratoryReceipt.v1",
            **payload, "scores": scores, "paired_bootstrap_ci": interval}
    # Round-trip only validated primitive JSON leaves, so caller-owned objects
    # cannot mutate the returned receipt. Hash is content integrity, not custody.
    return {**parse_json(canonical_json(body)), "receipt_sha256": fingerprint(body)}


def verify_exploratory_receipt(receipt):
    """Rebuild and verify the canonical receipt without changing Registry."""
    if (type(receipt) is not dict or
            type(receipt.get("version")) is not str or
            receipt.get("version") != "APE.ExploratoryReceipt.v1"):
        raise ValueError("unsupported exploratory receipt")
    if type(receipt.get("receipt_sha256")) is not str:
        raise ValueError("missing or invalid exploratory receipt digest")
    payload = {k: v for k, v in receipt.items() if k not in ("version", "receipt_sha256")}
    rebuilt = seal_exploratory_receipt(payload)
    if (receipt["receipt_sha256"] != rebuilt["receipt_sha256"] or
            canonical_json(receipt) != canonical_json(rebuilt)):
        raise ValueError("exploratory receipt content or digest mismatch")
    return rebuilt


# A separate reference-only contract. Unlike the legacy receipt, each family
# identifies the forecast target as well as its metric names. Do not treat
# count NLL or weighted survival losses as binary log loss/Brier.
_TYPED_FAMILIES = {
    "binary": (("brier", "binary_log_loss"), ("station_day", "calendar_day", "forecast_pair")),
    "quantile": (("mean_pinball", "wis"), ("calendar_day", "forecast_pair")),
    "count": (("count_nll", "event_brier"), ("calendar_day",)),
    "ordinal": (("normalized_rps", "multiclass_brier", "clipped_multiclass_nll"), ("specimen_row",)),
    "survival_horizon": (("horizon_brier", "ipcw_horizon_brier"), ("horizon_cell",)),
    "nominal_multiclass": (("multiclass_brier", "clipped_multiclass_nll"), ("synthetic_world",)),
    "target_label_audit": (("multiclass_brier", "clipped_multiclass_nll", "population_brier_risk",
                            "selection_regret", "false_selection_count", "missed_benefit_count"),
                           ("synthetic_world",)),
    "binary_sensor_decision": (("brier", "binary_log_loss", "illustrative_paid_reject_cost"),
                               ("sensor_row",)),
    "binary_synthetic_world": (("brier", "binary_log_loss"), ("synthetic_world",)),
    "conditional_count_observed_N": (("conditional_count_nll", "conditional_majority_event_brier",
                                      "conditional_count_interval_score_80", "conditional_share_interval_score_80",
                                      "diagnostic_coverage_80", "diagnostic_count_width_80",
                                      "diagnostic_signed_share_bias", "diagnostic_absolute_share_error"),
                                     ("calendar_day",)),
    "joint_count_calendar": (("joint_count_nll", "marginal_total_count_nll", "conditional_component_count_nll",
                              "marginal_total_interval_score_80", "conditional_component_interval_score_80",
                              "diagnostic_marginal_total_coverage_80", "diagnostic_conditional_component_coverage_80"),
                             ("calendar_day",)),
    "joint_count_synthetic_world": (("joint_count_nll", "marginal_total_count_nll",
                                     "conditional_component_count_nll"), ("synthetic_world",)),
    "count_item_month": (("count_nll", "zero_event_brier"), ("item_series",)),
    "count_synthetic_series": (("count_nll", "zero_event_brier"), ("synthetic_series",)),
    "discrete_pit_diagnostic": (("diagnostic_sample_raw_pit_tv", "diagnostic_sample_randomized_pit_tv",
                                 "diagnostic_sample_fractional_pit_tv", "diagnostic_exact_raw_pit_tv",
                                 "diagnostic_exact_randomized_pit_tv", "diagnostic_group_exact_randomized_pit_tv",
                                 "diagnostic_lag_observed_correlation", "diagnostic_lag_randomized_pit_correlation"),
                                ("synthetic_world",)),
}
_TYPED_UNITS = {
    "station_day": ("date_group",),
    "calendar_day": (),
    "forecast_pair": (),
    "specimen_row": ("feature_group",),
    "horizon_cell": ("evaluation_case", "synthetic_world"),
}
_TYPED_INTERVALS = {
    "date_block_bootstrap": "station_day",
    "calendar_block_bootstrap": "calendar_day",
    "feature_group_bootstrap": "specimen_row",
    "synthetic_world_monte_carlo": "horizon_cell",
    "paired_bootstrap": "forecast_pair",
}
# Explicit profile-specific count relationships. Audit labels belong to a
# separate nested audit sample, not the held cases, so never compare those
# two denominators or sum them. Legacy unit chains remain unchanged.
_TYPED_PROFILES = {
    "nominal_multiclass": ("SYNTHETIC", ("synthetic_world", "held_case", "arm_evaluation"),
                           (("synthetic_world", "held_case"), ("held_case", "arm_evaluation"))),
    "target_label_audit": ("SYNTHETIC", ("synthetic_world", "held_case", "unique_audit_label"),
                           (("synthetic_world", "held_case"), ("synthetic_world", "unique_audit_label"))),
    "binary_synthetic_world": ("SYNTHETIC", ("synthetic_world", "held_case", "arm_evaluation"),
                              (("synthetic_world", "held_case"), ("held_case", "arm_evaluation"))),
    "conditional_count_observed_N": ("PUBLIC_RETROSPECTIVE", ("calendar_day",), ()),
    "joint_count_calendar": ("PUBLIC_RETROSPECTIVE", ("calendar_day", "train_calendar_day", "arm_evaluation"),
                             (("calendar_day", "arm_evaluation"),)),
    "joint_count_synthetic_world": ("SYNTHETIC", ("synthetic_world", "train_case", "held_case", "arm_evaluation"),
                                    (("synthetic_world", "train_case"), ("synthetic_world", "held_case"),
                                     ("held_case", "arm_evaluation"))),
    "count_item_month": ("PUBLIC_RETROSPECTIVE", ("item_series", "shared_month", "held_cell"),
                         (("item_series", "held_cell"), ("shared_month", "held_cell"))),
    "count_synthetic_series": ("SYNTHETIC", ("synthetic_series", "regime_budget_cell", "held_cell"),
                               (("regime_budget_cell", "synthetic_series"), ("synthetic_series", "held_cell"))),
    # Counts belong to the simulated portion; exact population PIT uses no
    # simulated denominator. These are diagnostic references, never scores.
    "discrete_pit_diagnostic": ("SYNTHETIC", ("synthetic_world", "simulated_count"),
                               (("synthetic_world", "simulated_count"),)),
    "binary_sensor_decision": ("PUBLIC_RETROSPECTIVE",
                               ("sensor_row", "clock_hour_group", "clock_date_group"),
                               (("clock_date_group", "clock_hour_group"), ("clock_hour_group", "sensor_row"))),
}
# New intervals are metric-specific. In particular the clock-hour block
# cost sensitivity can never be attached to Brier or binary log loss.
_TYPED_PROFILE_INTERVALS = {
    "nominal_multiclass": {"world_paired_brier_normal_ci": ("multiclass_brier",)},
    "target_label_audit": {"world_paired_brier_normal_ci": ("multiclass_brier",)},
    "binary_sensor_decision": {"clock_hour_1h_block_cost_bootstrap": ("illustrative_paid_reject_cost",)},
    "binary_synthetic_world": {"world_paired_binary_brier_normal_ci": ("brier",),
                               "world_paired_binary_log_loss_normal_ci": ("binary_log_loss",)},
    "conditional_count_observed_N": {"calendar_block_bootstrap": ("conditional_count_nll",
                                      "conditional_count_interval_score_80",
                                      "conditional_share_interval_score_80")},
    "joint_count_calendar": {"calendar_block_bootstrap": ("joint_count_nll", "marginal_total_count_nll",
                               "conditional_component_count_nll", "marginal_total_interval_score_80",
                               "conditional_component_interval_score_80")},
    "joint_count_synthetic_world": {"world_paired_joint_nll_normal_ci": ("joint_count_nll",),
                                    "world_paired_marginal_nll_normal_ci": ("marginal_total_count_nll",),
                                    "world_paired_conditional_nll_normal_ci": ("conditional_component_count_nll",)},
    "count_item_month": {"item_series_cluster_bootstrap": ("count_nll", "zero_event_brier"),
                         "synchronized_month_block_bootstrap": ("count_nll", "zero_event_brier")},
    "count_synthetic_series": {"synthetic_series_paired_nll_bootstrap": ("count_nll",)},
    "discrete_pit_diagnostic": {},
}
_TYPED_VERSION = "APE.TypedEvidenceReference.v1"


def seal_typed_evidence(payload):
    """Seal declared exploratory references, not observed losses or authenticity.

    One attempt per reference. Metric rows identify an ordered comparison and
    the optional uncertainty method and exact evidence member digest. Counts
    describe that attempt only. Pre-data failure has no model/data/count/score
    commitment: its evidence digest identifies the original failure receipt.
    """
    import re

    def fields(value, keys):
        if type(value) is not dict or set(value) != set(keys.split()):
            raise ValueError("unexpected typed evidence fields")

    def token(value):
        # A short machine label, safe for the Markdown table as well as JSON.
        if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
            raise ValueError("invalid typed evidence label")

    def digest(value):
        if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("invalid typed evidence digest")

    fields(payload, "attempt_id family cohort status protocol_sha256 archive_sha256 "
           "evidence_sha256 evaluation_unit counts comparisons failure_reason formal_gate_advanced")
    for key in ("attempt_id", "family", "cohort", "status"):
        token(payload[key])
    for key in ("protocol_sha256", "archive_sha256", "evidence_sha256"):
        digest(payload[key])
    if payload["formal_gate_advanced"] is not False:
        raise ValueError("typed evidence cannot advance formal gates")
    family, lane, status = (payload[k] for k in ("family", "cohort", "status"))
    if family not in _TYPED_FAMILIES:
        raise ValueError("unknown typed metric family")
    metrics, units = _TYPED_FAMILIES[family]
    unit, counts, comparisons = (payload[k] for k in ("evaluation_unit", "counts", "comparisons"))
    if status == "PRE_DATA_NO_SCORE":
        if (lane != "PRE_DATA_SOURCE_FAILURE" or unit is not None or counts is not None
                or type(comparisons) is not list or comparisons
                or payload["failure_reason"] is None):
            raise ValueError("pre-data failure must have no evaluation or comparison")
        token(payload["failure_reason"])
    elif status == "EVALUATED_REFERENCE":
        if (lane not in ("PUBLIC_RETROSPECTIVE", "PUBLIC_RETROSPECTIVE_NON_TEMPORAL", "SYNTHETIC")
                or (family == "survival_horizon" and lane != "SYNTHETIC")
                or payload["failure_reason"] is not None
                or type(unit) is not str or unit not in units):
            raise ValueError("inconsistent typed evaluation family, unit or lane")
        if family in _TYPED_PROFILES:
            required_lane, count_keys, ordered = _TYPED_PROFILES[family]
            # Optional distinct gold sensor calibration sample, never part of
            # held cases or logical arm evaluations. Both exact key sets are
            # supported; a non-gold experiment need not invent zero pairs.
            if family == "binary_synthetic_world" and type(counts) is dict and "gold_calibration_pair" in counts:
                count_keys += ("gold_calibration_pair",)
                ordered += (("synthetic_world", "gold_calibration_pair"),)
            if lane != required_lane:
                raise ValueError("inconsistent typed evaluation family, unit or lane")
        else:
            extras = _TYPED_UNITS[unit]
            count_keys = (unit, *extras)
            ordered = tuple(zip(extras, (unit, *extras)))
        fields(counts, " ".join(count_keys))
        if (any(type(v) is not int or not 0 < v <= 10**15 for v in counts.values())
                or any(counts[smaller] > counts[larger] for smaller, larger in ordered)
                or (family == "count_item_month" and counts["held_cell"] > counts["item_series"] * counts["shared_month"])):
            raise ValueError("invalid typed evaluation counts")
        if type(comparisons) is not list or not 1 <= len(comparisons) <= 64:
            raise ValueError("expected bounded typed comparison references")
        seen = set()
        for item in comparisons:
            fields(item, "metric_id candidate comparator interval")
            for key in ("metric_id", "candidate", "comparator"):
                token(item[key])
            metric, candidate, comparator = (item[k] for k in ("metric_id", "candidate", "comparator"))
            identity = (metric, candidate, comparator)
            if metric not in metrics or candidate == comparator or identity in seen:
                raise ValueError("inconsistent or duplicate typed comparison")
            seen.add(identity)
            interval = item["interval"]
            if interval is not None:
                fields(interval, "method evidence_sha256 member_key")
                token(interval["method"])
                token(interval["member_key"])
                digest(interval["evidence_sha256"])
                if family in _TYPED_PROFILES:
                    if metric not in _TYPED_PROFILE_INTERVALS[family].get(interval["method"], ()):
                        raise ValueError("interval method inconsistent with evaluation unit or metric")
                elif _TYPED_INTERVALS.get(interval["method"]) != unit:
                    raise ValueError("interval method inconsistent with evaluation unit")
    else:
        raise ValueError("unknown typed evidence status")
    body = {"version": _TYPED_VERSION, **payload}
    return {**parse_json(canonical_json(body)), "reference_sha256": fingerprint(body)}


def verify_typed_evidence(reference):
    """Reject inconsistent metadata even if caller recomputed its digest."""
    if (type(reference) is not dict or reference.get("version") != _TYPED_VERSION
            or type(reference.get("reference_sha256")) is not str):
        raise ValueError("unsupported typed evidence reference")
    rebuilt = seal_typed_evidence({k: v for k, v in reference.items()
                                   if k not in ("version", "reference_sha256")})
    if canonical_json(reference) != canonical_json(rebuilt):
        raise ValueError("typed evidence content or digest mismatch")
    return rebuilt
