"""Append-only R1 experiment registration and deterministic evidence."""
import sqlite3
from contextlib import closing
from .core import check, canonical_json, fingerprint, code_fingerprint, parse_json, timestamp
from .data import verify_dataset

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
