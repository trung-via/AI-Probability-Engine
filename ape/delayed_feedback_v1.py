"""Opt-in offline delayed-label journal. Structural evidence, not a live ledger.

Labels are admissible only when their target has ended and their recorded first
receipt precedes the prediction cutoff. Correction versions are diagnostic only;
the first-observed learning lane is append-only. No file/network side effects.
"""
from copy import deepcopy
from datetime import timezone
from .core import fingerprint, timestamp, finite_number

_MAX_EVENTS = 10000
_PRED = {"prediction_id", "cutoff", "target_end", "expert_probabilities",
         "issued_probabilities", "effective_weights"}
_LABEL = {"prediction_id", "label_version", "supersedes", "available_at", "value"}


def _utc(x):
    return timestamp(x).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _text(x):
    return type(x) is str and bool(x.strip()) and len(x) <= 256


def _p(x):
    return finite_number(x) and 0 <= x <= 1


def _map(x, nullable=False):
    return (type(x) is dict and bool(x) and len(x) <= 64 and
            all(_text(k) and (_p(v) or (nullable and v is None))
                for k, v in x.items()))


def _pred(body):
    if type(body) is not dict or set(body) != _PRED:
        raise ValueError("prediction fields")
    if not _text(body["prediction_id"]):
        raise ValueError("prediction id")
    p = deepcopy(body)
    p["cutoff"], p["target_end"] = _utc(p["cutoff"]), _utc(p["target_end"])
    if timestamp(p["cutoff"]) >= timestamp(p["target_end"]):
        raise ValueError("target must end strictly after cutoff")
    if not _map(p["expert_probabilities"], nullable=True) or not _map(p["issued_probabilities"]):
        raise ValueError("probability maps")
    if not any(v is not None for v in p["expert_probabilities"].values()):
        raise ValueError("no available expert")
    if type(p["effective_weights"]) is not dict or set(p["effective_weights"]) != set(p["issued_probabilities"]):
        raise ValueError("policy weights map")
    active = {k for k, v in p["expert_probabilities"].items() if v is not None}
    for policy, weights in p["effective_weights"].items():
        if (not _map(weights) or not set(weights) <= active or
                abs(sum(weights.values()) - 1.0) > 1e-12):
            raise ValueError("policy weights")
        reconstructed = sum(p["expert_probabilities"][k] * v for k, v in weights.items())
        if abs(reconstructed - p["issued_probabilities"][policy]) > 1e-12:
            raise ValueError("policy probability mismatch")
    return p


def _label(body):
    if type(body) is not dict or set(body) != _LABEL:
        raise ValueError("label fields")
    if not _text(body["prediction_id"]) or not _text(body["label_version"]):
        raise ValueError("label id")
    if body["supersedes"] is not None and (not _text(body["supersedes"]) or
                                          body["supersedes"] == body["label_version"]):
        raise ValueError("supersedes id")
    if type(body["value"]) is not int or body["value"] not in (0, 1):
        raise ValueError("binary label")
    label = deepcopy(body)
    label["available_at"] = _utc(label["available_at"])
    return label


class DelayedLabelJournal:
    """Replayable in-memory journal of offline predict/receive events.

    Receipt order is monotone in explicit event time. Multiple events at equal
    times are allowed, but a received label is never visible at that exact
    cutoff (unknown same-time order). Snapshot is structurally hash-bound;
    caller owns authentication of real timestamps, source and custody.
    """
    def __init__(self):
        self._events = []
        self._predictions = {}
        self._versions = {}
        self._received = {}
        self._last = {}
        self._clock = None

    def _check_clock(self, at):
        if len(self._events) >= _MAX_EVENTS:
            raise ValueError("journal event budget")
        if self._clock is not None and timestamp(at) < timestamp(self._clock):
            raise ValueError("journal receipt time moved backwards")

    def _append(self, at, event):
        self._events.append(deepcopy(event))
        self._clock = at

    def predict(self, body):
        p = _pred(body)
        self._check_clock(p["cutoff"])
        pid = p["prediction_id"]
        if pid in self._predictions:
            raise ValueError("immutable prediction id already issued")
        sealed = {**p, "prediction_sha256": fingerprint(p)}
        self._predictions[pid] = sealed
        self._append(p["cutoff"], {"kind": "PREDICT", "prediction": sealed})
        return deepcopy(sealed)

    def receive(self, body, received_at):
        label = _label(body)
        receipt = _utc(received_at)
        self._check_clock(receipt)
        pid, ver = label["prediction_id"], label["label_version"]
        if pid not in self._predictions:
            raise ValueError("unknown offline prediction")
        p = self._predictions[pid]
        if (timestamp(label["available_at"]) < timestamp(p["target_end"]) or
                timestamp(receipt) < timestamp(label["available_at"])):
            raise ValueError("immature or not-yet-available label")
        key = (pid, ver)
        if key in self._versions:
            if self._versions[key] != label:
                raise ValueError("conflicting label version")
            disposition = "DUPLICATE_NO_UPDATE"
        else:
            prev = self._last.get(pid)
            if label["supersedes"] != prev:
                raise ValueError("revision must supersede latest received version")
            if prev is not None:
                old = self._versions[(pid, prev)]
                if timestamp(label["available_at"]) <= timestamp(old["available_at"]):
                    raise ValueError("revision availability must be later")
            disposition = "FIRST_OBSERVED" if prev is None else "REVISION_DIAGNOSTIC_ONLY"
            self._versions[key] = label
            self._received[key] = receipt
            self._last[pid] = ver
        event = {"kind": "RECEIVE", "label": label, "received_at": receipt,
                 "disposition": disposition}
        self._append(receipt, event)
        return deepcopy(event)

    def matured(self, cutoff):
        """First observed label records received strictly before cutoff."""
        when = timestamp(cutoff)
        rows = []
        for event in self._events:
            if event["kind"] != "RECEIVE" or event["disposition"] != "FIRST_OBSERVED":
                continue
            if timestamp(event["received_at"]) >= when:
                continue
            label = event["label"]
            p = self._predictions[label["prediction_id"]]
            rows.append({"prediction": deepcopy(p), "label": deepcopy(label),
                         "received_at": event["received_at"]})
        return rows

    def latest_revisions(self, cutoff):
        """As-received sensitivity only; never feeds mature first-label rows."""
        when = timestamp(cutoff)
        latest = {}
        for event in self._events:
            if event["kind"] != "RECEIVE" or event["disposition"] == "DUPLICATE_NO_UPDATE":
                continue
            if timestamp(event["received_at"]) < when:
                latest[event["label"]["prediction_id"]] = deepcopy(event)
        return latest

    def pending(self, cutoff):
        when = timestamp(cutoff)
        done = {r["prediction"]["prediction_id"] for r in self.matured(cutoff)}
        return sorted(pid for pid, pred in self._predictions.items()
                      if timestamp(pred["cutoff"]) <= when and pid not in done)

    def checkpoint(self):
        body = {"schema": "APE.DelayedLabelJournal.v1", "events": deepcopy(self._events)}
        return {**body, "sha256": fingerprint(body)}

    @classmethod
    def restore(cls, checkpoint):
        if type(checkpoint) is not dict or set(checkpoint) != {"schema", "events", "sha256"}:
            raise ValueError("checkpoint fields")
        body = {k: v for k, v in checkpoint.items() if k != "sha256"}
        if body["schema"] != "APE.DelayedLabelJournal.v1" or fingerprint(body) != checkpoint["sha256"]:
            raise ValueError("checkpoint hash/schema")
        events = body["events"]
        if type(events) is not list or len(events) > _MAX_EVENTS:
            raise ValueError("checkpoint event budget")
        out = cls()
        for e in events:
            if type(e) is not dict:
                raise ValueError("checkpoint event")
            if e.get("kind") == "PREDICT" and set(e) == {"kind", "prediction"}:
                if type(e["prediction"]) is not dict or set(e["prediction"]) != _PRED | {"prediction_sha256"}:
                    raise ValueError("checkpoint prediction")
                rebuilt = out.predict({k: v for k, v in e["prediction"].items() if k != "prediction_sha256"})
                if rebuilt != e["prediction"]:
                    raise ValueError("checkpoint prediction mismatch")
            elif e.get("kind") == "RECEIVE" and set(e) == {"kind", "label", "received_at", "disposition"}:
                if out.receive(e["label"], e["received_at"]) != e:
                    raise ValueError("checkpoint receipt mismatch")
            else:
                raise ValueError("checkpoint event kind/fields")
        if out.checkpoint() != checkpoint:
            raise ValueError("checkpoint replay mismatch")
        return out
