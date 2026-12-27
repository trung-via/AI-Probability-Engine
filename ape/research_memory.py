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



# P117-P119: private, append-only evidence projection; existing R1 registry and
# typed receipts remain unchanged. A verified inventory archive is NOT proof
# of the original studies' raw data, model execution, or scientific validity.
_MEMORY_VERSION = "APE.ResearchMemory.v1"
_P91_MEMBERS = frozenset(("research_inventory.json", "algorithm_capability_matrix.json",
                          "integration_backlog.json", "research_gap_report.md",
                          "verification.json", "build_inventory.py"))
_MEMORY_ARCHIVE_CAP = 32 * 1024 * 1024
_MEMORY_TOTAL_CAP = 64 * 1024 * 1024
_MEMORY_MEMBER_CAP = 32 * 1024 * 1024


def _memory_fields(value, keys):
    if type(value) is not dict or set(value) != set(keys.split()):
        raise ValueError("unexpected research memory fields")


def _memory_text(value, maximum=10000):
    if type(value) is not str or not value.strip() or len(value) > maximum:
        raise ValueError("invalid research memory text")
    return value


def _memory_digest(value):
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("invalid research memory digest")
    return value


def _memory_id(value):
    if type(value) is not int or not 0 < value <= 10**18:
        raise ValueError("invalid receipt ID")
    return value


def _memory_receipt(value):
    """Read receipt text; do not attest remote authorship or original study artifacts."""
    import hashlib
    _memory_fields(value, "id url created_at body")
    n = _memory_id(value["id"])
    if value["url"] != f"https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-{n}":
        raise ValueError("receipt source mismatch")
    timestamp(value["created_at"])
    text = _memory_text(value["body"], 200000)
    return {**value, "body_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def _memory_claim(value, receipt_ids):
    _memory_fields(value, "kind text receipt_id falsification control_evidence")
    if value["kind"] not in ("OBSERVATION", "HYPOTHESIS", "SOURCE_REPORTED_CAUSE_UNVERIFIED"):
        raise ValueError("invalid learning claim kind")
    if _memory_id(value["receipt_id"]) not in receipt_ids:
        raise ValueError("claim source absent")
    _memory_text(value["text"])
    _memory_text(value["falsification"])
    control = value["control_evidence"]
    # This reference-only projection never reopens actual control artifacts.
    # Even a distinct receipt or supplied text claiming causality is not verification.
    if control is not None:
        raise ValueError("verified control artifacts are outside this reference-only projection")
    return value


def _read_p91_archive(path, expected_sha256):
    """Bounded local read, no extraction or network. Manifest digests are integrity, not authority."""
    import hashlib
    import io
    import zipfile
    from pathlib import Path
    expected = _memory_digest(expected_sha256)
    with Path(path).open("rb") as handle:
        raw = handle.read(_MEMORY_ARCHIVE_CAP + 1)
    if len(raw) > _MEMORY_ARCHIVE_CAP or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("inventory archive bytes mismatch or too large")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            names = [e.filename for e in entries]
            if (len(entries) != len(_P91_MEMBERS) or set(names) != _P91_MEMBERS
                    or len(set(names)) != len(names)
                    or any(e.is_dir() or e.flag_bits & 1 or e.file_size < 0
                           or e.file_size > _MEMORY_MEMBER_CAP
                           or e.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                           for e in entries)
                    or sum(e.file_size for e in entries) > _MEMORY_TOTAL_CAP):
                raise ValueError("invalid bounded inventory archive members")
            members = {}
            for e in entries:
                with z.open(e) as handle:
                    b = handle.read(_MEMORY_MEMBER_CAP + 1)
                if len(b) != e.file_size or len(b) > _MEMORY_MEMBER_CAP:
                    raise ValueError("inventory member size mismatch")
                members[e.filename] = b
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError) as exc:
        raise ValueError("invalid inventory archive") from exc
    verify = parse_json(members["verification.json"].decode("utf-8"))
    hashes = verify["artifact_sha256"]
    if (type(hashes) is not dict or set(hashes) != {"research_inventory.json",
                                                    "algorithm_capability_matrix.json",
                                                    "integration_backlog.json",
                                                    "research_gap_report.md"}):
        raise ValueError("inventory manifest members mismatch")
    for name, digest in hashes.items():
        if hashlib.sha256(members[name]).hexdigest() != _memory_digest(digest):
            raise ValueError("inventory member digest mismatch")
    inventory = parse_json(members["research_inventory.json"].decode("utf-8"))
    matrix = parse_json(members["algorithm_capability_matrix.json"].decode("utf-8"))
    return inventory, matrix, hashes


def ingest_research_inventory(archive_path, expected_sha256, supplemental=()):
    """Build a private deterministic M12 memory snapshot from exact P91 bytes.

    Supplemental entries are supplied receipt texts, never claims that their
    reported raw archives have been reopened. Preserve 1:N associations while
    deduplicating receipt bodies by authenticated reference identity/content.
    """
    inventory, matrix, hashes = _read_p91_archive(archive_path, expected_sha256)
    if inventory.get("version") != "APE.P91.ResearchInventory.v1" or matrix.get("base") != inventory.get("base"):
        raise ValueError("unsupported P91 inventory version or base")
    research, capabilities = inventory.get("research"), matrix.get("capabilities")
    if (type(research) is not list or not 1 <= len(research) <= 4096
            or type(capabilities) is not list or len(capabilities) > 256
            or inventory.get("core_count") != len(research)
            or type(supplemental) not in (list, tuple) or len(supplemental) > 256):
        raise ValueError("invalid inventory collection")
    receipts = {}
    origins = {}
    records = []

    def admit(raw, origin):
        item = _memory_receipt(raw)
        key = item["id"]
        if key in receipts and receipts[key] != item:
            raise ValueError("conflicting receipt ID/content")
        receipts[key] = item
        origins.setdefault(key, set()).add(origin)
        return key

    for row in research:
        relations = row["receipt_evidence"]
        if type(relations) is not list or not relations or len(relations) > 256:
            raise ValueError("invalid receipt association")
        ids = [admit(x, "P91_INVENTORY_REFERENCE") for x in relations]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate within-study receipt association")
        primary = _memory_id(row["primary_terminal"])
        if primary not in ids or receipts[primary]["body_sha256"] != _memory_digest(row["receipt_body_sha256"]):
            raise ValueError("primary receipt text mismatch")
        records.append({
            "research_id": row["id"], "family": row["family"], "method": row["method"],
            "cohort": row["cohort"], "summary": row["summary"], "receipt_ids": sorted(ids),
            "primary_receipt_id": primary, "variants": row["variants"],
            "configuration_source": row["condition_and_result_source"],
            "transfer_scope": row["dependence_or_variant_limit"],
            "integration": row["integration"], "reported_artifact_ids": row["reported_library_ids"],
            "reported_digest_tokens": row["reported_digest_tokens"],
            "original_study_artifacts": "REFERENCE_ONLY_NOT_REOPENED",
            "claims": [], "origin": "P91"
        })
    original_ids = set(receipts)
    if (len(original_ids) != inventory.get("original_receipt_count")
            or sum(len(r["variants"]) for r in records) != inventory.get("variants_count")):
        raise ValueError("inventory count mismatch")
    for entry in supplemental:
        _memory_fields(entry, "research_id family method cohort summary receipt configuration_source transfer_scope claims reported_artifact_ids reported_digest_tokens")
        key = admit(entry["receipt"], "SUPPLIED_RECEIPT_TEXT")
        records.append({k: entry[k] for k in ("research_id", "family", "method", "cohort",
                                              "summary", "configuration_source", "transfer_scope",
                                              "claims", "reported_artifact_ids", "reported_digest_tokens")}
                       | {"receipt_ids": [key], "primary_receipt_id": key, "variants": [],
                          "integration": None, "original_study_artifacts": "REFERENCE_ONLY_NOT_REOPENED",
                          "origin": "SUPPLEMENTAL"})
    body = {"version": _MEMORY_VERSION, "provenance_status": "STRUCTURAL_ONLY_NOT_ARCHIVE_ATTESTED",
            "source_archive_sha256": expected_sha256,
            "source_member_sha256s": hashes, "inventory_base": inventory["base"],
            "records": sorted(records, key=lambda x: x["research_id"]),
            "receipts": [{**receipts[k], "text_sources": sorted(origins[k])} for k in sorted(receipts)],
            "capabilities": sorted(capabilities, key=lambda x: x["id"]),
            "p91_unique_receipts": len(original_ids), "p91_associations": sum(len(r["receipt_ids"]) for r in records if r["origin"] == "P91"),
            "p91_variants": inventory["variants_count"], "formal_gates_advanced": False}
    return seal_research_memory(body)


def seal_research_memory(body):
    """Seal a structural snapshot; verification is not remote authentication."""
    _memory_fields(body, "version provenance_status source_archive_sha256 source_member_sha256s inventory_base records receipts capabilities p91_unique_receipts p91_associations p91_variants formal_gates_advanced")
    if (body["version"] != _MEMORY_VERSION or body["formal_gates_advanced"] is not False
            or body["provenance_status"] != "STRUCTURAL_ONLY_NOT_ARCHIVE_ATTESTED"):
        raise ValueError("unsupported research memory version or gate claim")
    _memory_digest(body["source_archive_sha256"])
    _memory_text(body["inventory_base"], 128)
    hashes = body["source_member_sha256s"]
    if type(hashes) is not dict or set(hashes) != {"research_inventory.json", "algorithm_capability_matrix.json", "integration_backlog.json", "research_gap_report.md"}:
        raise ValueError("invalid inventory member digest mapping")
    for digest in hashes.values():
        _memory_digest(digest)
    records, receipts, caps = (body[k] for k in ("records", "receipts", "capabilities"))
    if (type(records) is not list or not 1 <= len(records) <= 4352 or type(receipts) is not list
            or not 1 <= len(receipts) <= 100000 or type(caps) is not list or len(caps) > 256):
        raise ValueError("invalid memory collections")
    by_id = {}
    for receipt in receipts:
        _memory_fields(receipt, "id url created_at body body_sha256 text_sources")
        rebuilt = _memory_receipt({k: receipt[k] for k in ("id", "url", "created_at", "body")})
        if rebuilt["body_sha256"] != receipt["body_sha256"] or receipt["id"] in by_id:
            raise ValueError("duplicate or altered receipt")
        sources = receipt["text_sources"]
        if (type(sources) is not list or not sources or any(type(x) is not str for x in sources)
                or sources != sorted(set(sources))
                or not set(sources) <= {"P91_INVENTORY_REFERENCE", "SUPPLIED_RECEIPT_TEXT"}):
            raise ValueError("invalid receipt text provenance")
        by_id[receipt["id"]] = receipt
    if list(by_id) != sorted(by_id):
        raise ValueError("noncanonical receipt order")
    seen = set()
    p91_ids = set()
    p91_count = variants = 0
    all_ids = set()
    for record in records:
        _memory_fields(record, "research_id family method cohort summary receipt_ids primary_receipt_id variants configuration_source transfer_scope integration reported_artifact_ids reported_digest_tokens original_study_artifacts claims origin")
        for k in ("research_id", "family", "method", "cohort", "summary", "configuration_source", "transfer_scope"):
            _memory_text(record[k])
        rid = record["research_id"]
        if rid in seen:
            raise ValueError("duplicate research ID")
        seen.add(rid)
        ids = record["receipt_ids"]
        if (type(ids) is not list or not ids or any(type(i) is not int for i in ids)
                or ids != sorted(set(ids)) or not set(ids) <= set(by_id)
                or _memory_id(record["primary_receipt_id"]) not in ids):
            raise ValueError("invalid memory receipt links")
        all_ids.update(ids)
        if record["original_study_artifacts"] != "REFERENCE_ONLY_NOT_REOPENED":
            raise ValueError("unsupported study artifact verification claim")
        if record["origin"] not in ("P91", "SUPPLEMENTAL"):
            raise ValueError("invalid record origin")
        source = "P91_INVENTORY_REFERENCE" if record["origin"] == "P91" else "SUPPLIED_RECEIPT_TEXT"
        if any(source not in by_id[i]["text_sources"] for i in ids):
            raise ValueError("inconsistent receipt source")
        if type(record["variants"]) is not list or len(record["variants"]) > 256:
            raise ValueError("invalid variants")
        variant_ids = set()
        for variant in record["variants"]:
            _memory_fields(variant, "id status receipt")
            _memory_text(variant["id"])
            _memory_text(variant["status"])
            # P91 can point at a retained variant receipt not in this row's
            # own association list; it must still exist somewhere in the archive.
            if variant["id"] in variant_ids or _memory_id(variant["receipt"]) not in by_id:
                raise ValueError("invalid variant receipt reference")
            variant_ids.add(variant["id"])
        if record["origin"] == "P91":
            p91_ids.update(ids)
            p91_count += len(ids)
            variants += len(record["variants"])
            if type(record["integration"]) is not dict:
                raise ValueError("missing P91 integration metadata")
        elif record["variants"] or record["integration"] is not None:
            raise ValueError("supplemental cannot claim P91 integration")
        for k in ("reported_artifact_ids", "reported_digest_tokens"):
            if type(record[k]) is not list or len(record[k]) > 4096:
                raise ValueError("invalid artifact references")
            for item in record[k]:
                if k == "reported_artifact_ids":
                    _memory_text(item, 256)
                else:
                    # Preserve reported spelling; unlike verified bytes, an
                    # archival digest token may have uppercase hex.
                    _memory_digest(_memory_text(item, 64).lower())
        if type(record["claims"]) is not list or len(record["claims"]) > 128:
            raise ValueError("invalid learning claims")
        for claim in record["claims"]:
            _memory_claim(claim, ids)
    if ([r["research_id"] for r in records] != sorted(seen) or all_ids != set(by_id)
            or (len(p91_ids), p91_count, variants) != (body["p91_unique_receipts"], body["p91_associations"], body["p91_variants"])
            or any(type(body[k]) is not int for k in ("p91_unique_receipts", "p91_associations", "p91_variants"))):
        raise ValueError("memory counts/order or dangling receipt mismatch")
    cap_ids = []
    for cap in caps:
        if type(cap) is not dict:
            raise ValueError("invalid capability metadata")
        cap_ids.append(_memory_text(cap.get("id"), 256))
    if cap_ids != sorted(set(cap_ids)):
        raise ValueError("duplicate or noncanonical capabilities")
    sealed = parse_json(canonical_json(body))
    return {**sealed, "memory_sha256": fingerprint(sealed)}


def verify_research_memory(memory):
    if type(memory) is not dict or "memory_sha256" not in memory:
        raise ValueError("unsupported research memory")
    rebuilt = seal_research_memory({k: v for k, v in memory.items() if k != "memory_sha256"})
    if canonical_json(memory) != canonical_json(rebuilt):
        raise ValueError("memory digest mismatch")
    return rebuilt


def verify_research_memory_archive(memory, archive_path):
    """Reopen exact P91 bytes and compare the archive-derived projection.

    The returned local verification is scoped to P91 reference text/metadata.
    Supplemental text and all original study artifacts remain unverified.
    A persisted report digest alone does not prove this function was executed.
    """
    snapshot = verify_research_memory(memory)
    expected = ingest_research_inventory(archive_path, snapshot["source_archive_sha256"])
    for key in ("source_archive_sha256", "source_member_sha256s", "inventory_base",
                "capabilities", "p91_unique_receipts", "p91_associations", "p91_variants"):
        if canonical_json(snapshot[key]) != canonical_json(expected[key]):
            raise ValueError("P91 archive projection metadata mismatch")
    p91_records = [record for record in snapshot["records"] if record["origin"] == "P91"]
    if canonical_json(p91_records) != canonical_json(expected["records"]):
        raise ValueError("P91 archive projection record mismatch")
    # Exact associations and text are required; supplied identical supplemental
    # text can share an ID, but cannot alter its archive-derived receipt body.
    sources = [{**receipt, "text_sources": ["P91_INVENTORY_REFERENCE"]}
               for receipt in snapshot["receipts"] if "P91_INVENTORY_REFERENCE" in receipt["text_sources"]]
    if canonical_json(sources) != canonical_json(expected["receipts"]):
        raise ValueError("P91 archive projection receipt mismatch")
    body = {"version": "APE.ResearchMemoryArchiveVerification.v1",
            "memory_sha256": snapshot["memory_sha256"],
            "archive_sha256": snapshot["source_archive_sha256"],
            "status": "P91_LOCAL_BYTES_AND_PROJECTION_VERIFIED",
            "verified_unique_receipts": expected["p91_unique_receipts"],
            "verified_associations": expected["p91_associations"],
            "supplemental_status": "SUPPLIED_TEXT_NOT_ARCHIVE_VERIFIED",
            "original_study_artifacts": "REFERENCE_ONLY_NOT_REOPENED",
            "formal_gates_advanced": False}
    return {**body, "verification_sha256": fingerprint(body)}


def _research_replay_key(record, receipt):
    return fingerprint({"key_kind": "RESEARCH_CONTEXT_RECEIPT_KEY",
                        "research_id": record["research_id"], "family": record["family"],
                        "method": record["method"], "cohort": record["cohort"],
                        "primary_receipt_id": receipt["id"], "receipt_body_sha256": receipt["body_sha256"]})


def research_replay_key(memory, research_id):
    """Explicit prior context/receipt key; not proof of exact protocol bytes."""
    snapshot = verify_research_memory(memory)
    record = next((r for r in snapshot["records"] if r["research_id"] == research_id), None)
    if record is None:
        raise ValueError("unknown research replay reference")
    receipt = next(r for r in snapshot["receipts"] if r["id"] == record["primary_receipt_id"])
    return _research_replay_key(record, receipt)


def rank_research_proposals(memory, proposals):
    """Advisory deterministic retrieval, not scientific selection or dispatch."""
    snapshot = verify_research_memory(memory)
    if type(proposals) not in (list, tuple) or not 1 <= len(proposals) <= 256:
        raise ValueError("expected bounded proposals")
    normalize = lambda s: " ".join(s.casefold().split())
    results, seen = [], set()
    receipts = {r["id"]: r for r in snapshot["receipts"]}
    for proposal in proposals:
        _memory_fields(proposal, "proposal_id family method cohort novelty material_novelty replay_of decision cheap_test information transfer cost")
        for key in ("proposal_id", "family", "method", "cohort", "novelty", "decision", "cheap_test"):
            _memory_text(proposal[key])
        pid = proposal["proposal_id"]
        if pid in seen:
            raise ValueError("duplicate proposal ID")
        seen.add(pid)
        for key in ("information", "transfer", "cost"):
            if type(proposal[key]) is not int or not 0 <= proposal[key] <= 3:
                raise ValueError("invalid advisory ordinal priority")
        if type(proposal["material_novelty"]) is not bool:
            raise ValueError("material novelty statement required")
        replay = proposal["replay_of"]
        if replay is not None:
            _memory_fields(replay, "research_id replay_key")
            _memory_text(replay["research_id"])
            _memory_digest(replay["replay_key"])
        key = tuple(normalize(proposal[k]) for k in ("family", "method", "cohort"))
        matching = []
        explicit_replay = False
        for record in snapshot["records"]:
            record_key = tuple(normalize(record[k]) for k in ("family", "method", "cohort"))
            if key[0] != record_key[0]:
                continue
            if key == record_key:
                relation = "SAME_CONTEXT_REVIEW"
                if replay is not None and replay["research_id"] == record["research_id"]:
                    expected = _research_replay_key(record, receipts[record["primary_receipt_id"]])
                    if replay["replay_key"] != expected:
                        raise ValueError("prior research replay key mismatch")
                    if not proposal["material_novelty"]:
                        relation = "EXPLICIT_REPLAY_REFERENCE"
                        explicit_replay = True
            else:
                relation = "SAME_METHOD_NEW_COHORT" if key[1] == record_key[1] else "SAME_FAMILY"
            matching.append({"research_id": record["research_id"], "relation": relation,
                             "summary": record["summary"], "receipt_ids": record["receipt_ids"],
                             "claims": record["claims"], "transfer_scope": record["transfer_scope"],
                             "configuration_source": record["configuration_source"],
                             "original_study_artifacts": record["original_study_artifacts"]})
        if replay is not None and not any(m["research_id"] == replay["research_id"] and m["relation"] in ("SAME_CONTEXT_REVIEW", "EXPLICIT_REPLAY_REFERENCE") for m in matching):
            raise ValueError("prior research replay context mismatch")
        same_context = any(m["relation"] == "SAME_CONTEXT_REVIEW" for m in matching)
        order = {"EXPLICIT_REPLAY_REFERENCE": 0, "SAME_CONTEXT_REVIEW": 1,
                 "SAME_METHOD_NEW_COHORT": 2, "SAME_FAMILY": 3}
        status = ("DUPLICATE_REVIEW_EXISTING" if explicit_replay else
                  "SAME_CONTEXT_REVIEW" if same_context else "DISTINCT_REVIEW_ONLY")
        results.append({"proposal": proposal, "status": status,
                        "matches": sorted(matching, key=lambda m: (order[m["relation"]], m["research_id"])),
                        "advisory_score": proposal["information"] + proposal["transfer"] - proposal["cost"],
                        "automatic_dispatch": False})
    results.sort(key=lambda r: (r["status"] == "DUPLICATE_REVIEW_EXISTING", -r["advisory_score"], r["proposal"]["cost"], r["proposal"]["proposal_id"]))
    body = {"version": "APE.ResearchProposalRetrieval.v1", "memory_sha256": snapshot["memory_sha256"],
            "proposals": results, "formal_gates_advanced": False}
    return {**parse_json(canonical_json(body)), "report_sha256": fingerprint(body)}
