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
