"""Private local offline V3 research queue. No scheduler or external executor.

The ledger is a one-batch checkpoint, not a global registry or authorization.
Hashes protect structure; only known synthetic fixtures can actually run.
"""
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from .core import canonical_json, fingerprint, parse_json
from .mathematics import binary_brier, binary_log_loss
from .research_memory import (rank_research_proposals, verify_research_memory,
                              seal_exploratory_receipt, verify_exploratory_receipt)

VERSION = "APE.ResearchLoop.v3"
MAX_TASKS = 64
MAX_PLAN_BYTES = 32 * 1024 * 1024
MAX_DB_BYTES = 64 * 1024 * 1024
MAX_BUDGET = 10000
_FIXTURES = {
    "NEGATIVE_BINARY_V1": (1, 1, 1, 1, 1, 0, 0, 0, 0, 0),
    "POSITIVE_BINARY_V1": (1, 1, 1, 1, 1, 0, 1, 1, 1, 1),
}


def _fields(value, keys):
    if type(value) is not dict or set(value) != set(keys.split()):
        raise ValueError("unexpected research loop fields")


def _text(value, cap=10000):
    if type(value) is not str or not value.strip() or len(value) > cap:
        raise ValueError("invalid research loop text")
    return value


def _int(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid research loop integer")
    return value


def _digest(value):
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("invalid research loop digest")
    return value


def fixture_protocol(fixture_id):
    """Immutable source/shape/model contract for the only executable fixtures."""
    if type(fixture_id) is not str or fixture_id not in _FIXTURES:
        raise ValueError("unknown offline fixture")
    labels = _FIXTURES[fixture_id]
    return {
        "version": "APE.OfflineFixtureProtocol.v1", "fixture_id": fixture_id,
        "source_sha256": fingerprint({"fixture_id": fixture_id, "labels": list(labels)}),
        "source": "IN_CODE_PUBLIC_SYNTHETIC_FIXTURE", "seed": None,
        "split": {"train": list(range(6)), "test": list(range(6, len(labels)))},
        "baseline": {"probability": 0.5}, "model": "TRAIN_LABEL_RATE",
        "metric": "binary_brier", "secondary_metric": "binary_log_loss", "epsilon": 1e-12,
        "trial_budget": 1,
        "falsification": "candidate Brier >= baseline Brier",
        "stop": "one trial; retain baseline on adverse loss; no scientific promotion",
    }


def _validate_task(task):
    _fields(task, "proposal hypothesis protocol execution_scope constraints impact feasibility risk cost_units waiting_reason reopen_condition")
    _text(task["hypothesis"])
    _text(task["reopen_condition"])
    if task["waiting_reason"] is not None:
        _text(task["waiting_reason"])
    if task["execution_scope"] not in ("SYNTHETIC_OFFLINE", "EXTERNAL_OR_UNKNOWN"):
        raise ValueError("unknown execution scope")
    _int(task["cost_units"], 1, MAX_BUDGET)
    for key in ("impact", "feasibility", "risk"):
        _int(task[key], 0, 3)
    constraints = task["constraints"]
    if type(constraints) is not list or not 1 <= len(constraints) <= 32:
        raise ValueError("expected bounded constraint provenance")
    for constraint in constraints:
        _fields(constraint, "kind source rule")
        if constraint["kind"] not in ("OWNER", "SCIENTIFIC", "TOOL", "DEFAULT"):
            raise ValueError("unknown constraint provenance")
        _text(constraint["source"])
        _text(constraint["rule"])
    protocol = task["protocol"]
    _fields(protocol, "version fixture_id source_sha256 source seed split baseline model metric secondary_metric epsilon trial_budget falsification stop")
    for key in ("version", "fixture_id", "source", "model", "metric", "secondary_metric", "falsification", "stop"):
        _text(protocol[key])
    _digest(protocol["source_sha256"])
    _int(protocol["trial_budget"], 1, MAX_BUDGET)
    # Non-executable declarations are retained as inert metadata. Their exact
    # protocol hash is frozen; they cannot add an executor or authorize a source.
    canonical_json(protocol)


def _hypothesis_id(task):
    p = task["proposal"]
    normalize = lambda s: " ".join(s.casefold().split())
    return fingerprint({"version": "APE.ResearchHypothesis.v1",
                        "context": [normalize(p[k]) for k in ("family", "method", "cohort")],
                        "hypothesis": normalize(task["hypothesis"]),
                        "protocol_sha256": fingerprint(task["protocol"])})


def prepare_batch(memory, batch_budget, tasks):
    """Freeze one bounded offline batch from existing memory ranking.

    Material novelty remains separately stated by the proposer; this is advisory
    research triage, not automated permission or scientific admission.
    """
    memory = verify_research_memory(memory)
    _int(batch_budget, 1, MAX_BUDGET)
    if type(tasks) not in (list, tuple) or not 1 <= len(tasks) <= MAX_TASKS:
        raise ValueError("expected bounded research tasks")
    for task in tasks:
        _validate_task(task)
    ranking = rank_research_proposals(memory, [t["proposal"] for t in tasks])
    matches = {r["proposal"]["proposal_id"]: r for r in ranking["proposals"]}
    rows, seen = [], set()
    # Proposal IDs are input labels, not execution identity.
    for task in tasks:
        p = task["proposal"]
        result = matches[p["proposal_id"]]
        hid = _hypothesis_id(task)
        if hid in seen:
            raise ValueError("duplicate hypothesis identity in batch")
        seen.add(hid)
        protocol = task["protocol"]
        executable = (task["execution_scope"] == "SYNTHETIC_OFFLINE"
                      and protocol["fixture_id"] in _FIXTURES
                      and canonical_json(protocol) == canonical_json(fixture_protocol(protocol["fixture_id"])))
        if result["status"] == "DUPLICATE_REVIEW_EXISTING":
            status, reason = "DUPLICATE", "explicit prior context/receipt replay; no trial"
        elif not executable:
            status, reason = "REFUSED", "not an exact allowlisted offline fixture protocol"
        elif task["waiting_reason"] is not None:
            status, reason = "WAITING", task["waiting_reason"]
        elif not p["material_novelty"]:
            status, reason = "WAITING", "no material novelty stated; review existing context"
        else:
            status, reason = "READY", "explicit synthetic offline fixture only"
        score = (result["advisory_score"] + task["impact"] + task["feasibility"]
                 + int(p["material_novelty"]) - task["risk"])
        rows.append({"hypothesis_id": hid, "task": task, "protocol_sha256": fingerprint(protocol),
                     "initial_status": status, "reason": reason, "ranking_status": result["status"],
                     "prior_research_ids": [m["research_id"] for m in result["matches"]],
                     "priority_score": score})
    body = {"version": VERSION, "memory": memory, "memory_sha256": memory["memory_sha256"],
            "ranking_sha256": ranking["report_sha256"], "budget_units": batch_budget,
            "tasks": sorted(rows, key=lambda r: (-r["priority_score"], r["task"]["cost_units"], r["hypothesis_id"])),
            "execution": "KNOWN_SYNTHETIC_FIXTURES_ONLY", "formal_gates_advanced": False}
    if len(canonical_json(body).encode("utf-8")) > MAX_PLAN_BYTES:
        raise ValueError("research batch plan exceeds size bound")
    return {**parse_json(canonical_json(body)), "batch_sha256": fingerprint(body)}


def _verify_plan(plan):
    if type(plan) is not dict or "tasks" not in plan or type(plan["tasks"]) is not list:
        raise ValueError("invalid batch")
    expected = prepare_batch(plan["memory"], plan["budget_units"], [r["task"] for r in plan["tasks"]])
    if canonical_json(expected) != canonical_json(plan):
        raise ValueError("research batch plan changed")
    return expected


def _expected_receipt(protocol):
    """Pure deterministic score recomputation, not an executor invocation."""
    fixture_id = protocol["fixture_id"]
    if canonical_json(protocol) != canonical_json(fixture_protocol(fixture_id)):
        raise ValueError("unrecognized fixture protocol")
    labels = _FIXTURES[fixture_id]
    tr = [labels[i] for i in protocol["split"]["train"]]
    ys = [labels[i] for i in protocol["split"]["test"]]
    p = sum(tr) / len(tr)
    baseline = [protocol["baseline"]["probability"]] * len(ys)
    candidate = [p] * len(ys)
    scores = {name: {"brier": binary_brier(pred, ys),
                     "log_loss": binary_log_loss(pred, ys, epsilon=protocol["epsilon"])}
              for name, pred in (("baseline", baseline), ("candidate", candidate))}
    return seal_exploratory_receipt({
        "kind": "binary", "protocol_sha256": fingerprint(protocol),
        "source_sha256": protocol["source_sha256"],
        "model_sha256": fingerprint({"model": protocol["model"], "train": tr, "p": p}),
        "baseline_sha256": fingerprint(protocol["baseline"]), "scores": scores,
        "paired_bootstrap_ci": None, "paired_count": len(ys), "trial_count": 1,
        "adverse_count": sum((a-y)**2 > (b-y)**2 for a, b, y in zip(candidate, baseline, ys)),
        "disposition": ("PROMISING_UNCERTAIN" if scores["candidate"]["brier"] < scores["baseline"]["brier"]
                        else "RETAIN_BASE_STOP"),
        "formal_gate_advanced": False,
    })


def _execute_fixture(protocol):
    # No dynamic import, subprocess, URL, filesystem or arbitrary callable.
    return _expected_receipt(protocol)


def _validate_receipt(receipt, protocol):
    verified = verify_exploratory_receipt(receipt)
    if canonical_json(verified) != canonical_json(_expected_receipt(protocol)):
        raise ValueError("receipt does not match frozen deterministic synthetic fixture")
    return verified


def _regular_db(path):
    path = Path(path).absolute()
    st = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(st.st_mode) or st.st_size > MAX_DB_BYTES:
        raise ValueError("not a bounded regular queue file")
    return path


def _connect_existing(path):
    path = _regular_db(path)
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=10)
    conn.execute("PRAGMA synchronous=FULL")
    return conn


def _schema_check(conn):
    actual = conn.execute("SELECT name, type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
    if set(actual) != {("loop_manifest", "table"), ("loop_events", "table")}:
        raise ValueError("unexpected queue schema")
    expected = {"loop_manifest": ["id", "payload", "digest"], "loop_events": ["seq", "payload", "digest"]}
    for table, columns in expected.items():
        if [r[1] for r in conn.execute(f"PRAGMA table_info({table})")] != columns:
            raise ValueError("unexpected queue columns")


def initialize_batch(path, memory, batch_budget, tasks, *, require_new=False):
    """Create immutable local batch or read back same intent. Never overwrite.

    Fresh-only callers use the same atomic exclusive creation, not a
    check-then-create test. They never join an existing in-flight batch.
    """
    if type(require_new) is not bool:
        raise ValueError("invalid fresh-only initialization flag")
    plan = prepare_batch(memory, batch_budget, tasks)
    path = Path(path).absolute()
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if require_new:
            raise ValueError("fresh-only demo queue already exists")
        with closing(_connect_existing(path)) as conn:
            existing, _ = _read_state(conn)
            if canonical_json(existing) != canonical_json(plan):
                raise ValueError("queue already has a different batch")
        return read_checkpoint(path)
    os.close(fd)
    # If initialization is interrupted the existing incomplete file is refused,
    # never silently removed/recreated; there has been no fixture execution.
    with closing(_connect_existing(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE loop_manifest (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("CREATE TABLE loop_events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)")
        conn.execute("INSERT INTO loop_manifest VALUES (1, ?, ?)", (canonical_json(plan), plan["batch_sha256"]))
    return read_checkpoint(path)


def _read_state(conn):
    """Replay and validate ordered events, including structural/semantic receipt checks."""
    _schema_check(conn)
    manifest = conn.execute("SELECT id,payload,digest FROM loop_manifest").fetchall()
    if len(manifest) != 1 or manifest[0][0] != 1:
        raise ValueError("missing or duplicate batch manifest")
    _, raw, digest = manifest[0]
    if type(raw) is not str or len(raw.encode("utf-8")) > MAX_PLAN_BYTES:
        raise ValueError("invalid plan size")
    plan = _verify_plan(parse_json(raw))
    if digest != plan["batch_sha256"] or raw != canonical_json(plan):
        raise ValueError("stored batch digest mismatch")
    states = {row["hypothesis_id"]: {"status": row["initial_status"], "receipt": None,
                                    "reason": row["reason"], "spent": 0} for row in plan["tasks"]}
    by_id = {row["hypothesis_id"]: row for row in plan["tasks"]}
    last = digest
    spent = 0
    events = conn.execute("SELECT seq,payload,digest FROM loop_events ORDER BY seq LIMIT ?", (2 * MAX_TASKS + 1,)).fetchall()
    if len(events) > 2 * MAX_TASKS:
        raise ValueError("too many queue events")
    for i, (seq, payload, event_digest) in enumerate(events, 1):
        if type(payload) is not str or len(payload.encode("utf-8")) > MAX_PLAN_BYTES:
            raise ValueError("invalid event payload")
        body = parse_json(payload)
        _fields(body, "seq batch_sha256 hypothesis_id kind data previous_sha256")
        hid = body["hypothesis_id"]
        if (type(seq) is not int or seq != i or type(body["seq"]) is not int or body["seq"] != i
                or body["batch_sha256"] != digest or body["previous_sha256"] != last
                or type(hid) is not str or hid not in states or event_digest != fingerprint(body)
                or payload != canonical_json(body)):
            raise ValueError("invalid event chain")
        entry, row = states[hid], by_id[hid]
        kind, data = body["kind"], body["data"]
        if kind == "START":
            _fields(data, "cost_units protocol_sha256")
            cost = _int(data["cost_units"], 1, MAX_BUDGET)
            if (entry["status"] != "READY" or cost != row["task"]["cost_units"]
                    or data["protocol_sha256"] != row["protocol_sha256"] or spent + cost > plan["budget_units"]):
                raise ValueError("invalid budget reservation or START transition")
            spent += cost
            entry.update(status="STARTED", spent=cost, reason="fixture reservation committed")
        elif kind == "COMPLETE":
            _fields(data, "receipt")
            if entry["status"] != "STARTED":
                raise ValueError("invalid COMPLETE transition")
            receipt = _validate_receipt(data["receipt"], row["task"]["protocol"])
            entry.update(status="COMPLETED", receipt=receipt, reason=receipt["disposition"])
        elif kind == "UNKNOWN_EFFECT":
            _fields(data, "reason")
            if entry["status"] != "STARTED" or data["reason"] not in (
                    "INTERRUPTED_AFTER_RESERVATION_NO_RECEIPT", "EXECUTOR_OR_RECEIPT_FAILURE_NO_RETRY"):
                raise ValueError("invalid UNKNOWN transition")
            entry.update(status="UNKNOWN_EFFECT", reason=data["reason"])
        else:
            raise ValueError("unknown queue event kind")
        last = event_digest
    return plan, {"states": states, "spent": spent, "last": last, "event_count": len(events)}


def _append(conn, plan, state, hid, kind, data):
    body = {"seq": state["event_count"] + 1, "batch_sha256": plan["batch_sha256"],
            "hypothesis_id": hid, "kind": kind, "data": data, "previous_sha256": state["last"]}
    conn.execute("INSERT INTO loop_events VALUES (?, ?, ?)",
                 (body["seq"], canonical_json(body), fingerprint(body)))


def read_checkpoint(path):
    with closing(_connect_existing(path)) as conn, conn:
        conn.execute("BEGIN")
        plan, state = _read_state(conn)
    remaining = plan["budget_units"] - state["spent"]
    rows = []
    for row in plan["tasks"]:
        current = state["states"][row["hypothesis_id"]]
        if current["status"] == "READY":
            reason = "eligible offline" if row["task"]["cost_units"] <= remaining else "batch budget insufficient"
        else:
            reason = current["reason"]
        rows.append({"hypothesis_id": row["hypothesis_id"], "proposal_id": row["task"]["proposal"]["proposal_id"],
                     "protocol_sha256": row["protocol_sha256"], "status": current["status"],
                     "reason": reason, "reopen_condition": row["task"]["reopen_condition"],
                     "priority_score": row["priority_score"], "ranking_status": row["ranking_status"],
                     "spent_units": current["spent"], "receipt": current["receipt"]})
    ready = [r for r in rows if r["status"] == "READY"]
    if any(r["reason"] == "eligible offline" for r in ready):
        stop = "ELIGIBLE_WORK_REMAINS"
    elif ready:
        stop = "BATCH_BUDGET_INSUFFICIENT"
    elif any(r["status"] == "STARTED" for r in rows):
        stop = "INTERRUPTED_OR_IN_FLIGHT"
    else:
        stop = "NO_ELIGIBLE_OFFLINE_WORK"
    body = {"version": VERSION, "batch_sha256": plan["batch_sha256"], "memory_sha256": plan["memory_sha256"],
            "spent_units": state["spent"], "remaining_units": remaining, "event_count": state["event_count"],
            "last_event_sha256": state["last"], "items": rows, "stop_reason": stop,
            "formal_gates_advanced": False, "external_effects_authorized": False}
    return {**body, "checkpoint_sha256": fingerprint(body)}


def _recover(path):
    # Explicit recovery is only for a stopped earlier caller. No re-execution,
    # refund or inference about whether a reserved fixture finished.
    with closing(_connect_existing(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        plan, state = _read_state(conn)
        for hid, entry in state["states"].items():
            if entry["status"] == "STARTED":
                _append(conn, plan, state, hid, "UNKNOWN_EFFECT",
                        {"reason": "INTERRUPTED_AFTER_RESERVATION_NO_RECEIPT"})
                plan, state = _read_state(conn)


def _reserve_next(path):
    with closing(_connect_existing(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        plan, state = _read_state(conn)
        remaining = plan["budget_units"] - state["spent"]
        for row in plan["tasks"]:
            if state["states"][row["hypothesis_id"]]["status"] == "READY" and row["task"]["cost_units"] <= remaining:
                _append(conn, plan, state, row["hypothesis_id"], "START",
                        {"cost_units": row["task"]["cost_units"], "protocol_sha256": row["protocol_sha256"]})
                return row
    return None


def _finish(path, hid, kind, payload):
    with closing(_connect_existing(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        plan, state = _read_state(conn)
        if hid not in state["states"] or state["states"][hid]["status"] != "STARTED":
            raise ValueError("reservation no longer active; never replay")
        if kind == "COMPLETE":
            row = next(r for r in plan["tasks"] if r["hypothesis_id"] == hid)
            _validate_receipt(payload["receipt"], row["task"]["protocol"])
        _append(conn, plan, state, hid, kind, payload)
        _read_state(conn)  # fail closed before commit if event/state invalid


def run_batch(path, *, recover_interrupted=False, step_limit=MAX_TASKS):
    """Explicit finite offline invocation; no scheduler or external effect authority."""
    if type(recover_interrupted) is not bool:
        raise ValueError("invalid recovery flag")
    _int(step_limit, 1, MAX_TASKS)
    if recover_interrupted:
        _recover(path)
    for _ in range(step_limit):
        row = _reserve_next(path)
        if row is None:
            break
        hid = row["hypothesis_id"]
        # Reservation has COMMITTED before effect. KeyboardInterrupt/process
        # death leaves START and consumes cost; resume cannot launch it again.
        try:
            receipt = _execute_fixture(row["task"]["protocol"])
            _validate_receipt(receipt, row["task"]["protocol"])
        except Exception:
            _finish(path, hid, "UNKNOWN_EFFECT", {"reason": "EXECUTOR_OR_RECEIPT_FAILURE_NO_RETRY"})
        else:
            _finish(path, hid, "COMPLETE", {"receipt": receipt})
    return read_checkpoint(path)
