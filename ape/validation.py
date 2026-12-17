"""G04 metadata splits, as-of feature audit and synthetic holdout boundary.

The synthetic custodian is a contract demonstration, NOT an access-control
boundary. Real holdout custody requires a separate authenticated principal
and persistent external audit/release controls.
"""
from dataclasses import dataclass, asdict
from datetime import timezone
import re
import secrets
from threading import Lock

from .core import fingerprint, timestamp
from .mathematics import _probability, _integer, binary_brier, binary_log_loss


def _id(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty identifier required")
    return value


def _utc(value):
    try:
        return timestamp(value).astimezone(timezone.utc).isoformat(
            timespec="microseconds").replace("+00:00", "Z")
    except OverflowError as exc:
        raise ValueError("timestamp cannot be represented in UTC") from exc


@dataclass(frozen=True, slots=True)
class Sample:
    sample_id: str
    entity: str
    origin: str
    label_end: str
    label_available_at: str

    def __post_init__(self):
        _id(self.sample_id)
        _id(self.entity)
        for key in ("origin", "label_end", "label_available_at"):
            object.__setattr__(self, key, _utc(getattr(self, key)))
        if not self.origin < self.label_end <= self.label_available_at:
            raise ValueError("invalid target/availability order")


def _ordered_samples(samples):
    samples = tuple(samples)
    if not all(type(s) is Sample for s in samples):
        raise ValueError("Sample metadata required")
    if len({s.sample_id for s in samples}) != len(samples):
        raise ValueError("duplicate sample ID")
    return tuple(sorted(samples, key=lambda s: (s.origin, s.sample_id)))


def _partition(samples, calibration_start, test_start):
    if calibration_start >= test_start:
        raise ValueError("split boundaries not ordered")
    train = tuple(s for s in samples if s.origin < calibration_start)
    cal = tuple(s for s in samples if calibration_start <= s.origin < test_start)
    test = tuple(s for s in samples if s.origin >= test_start)
    if not all((train, cal, test)):
        raise ValueError("all three original folds must be nonempty")
    kept_train = tuple(s for s in train if s.label_available_at < cal[0].origin)
    kept_cal = tuple(s for s in cal if s.label_available_at < test[0].origin)
    if not all((kept_train, kept_cal, test)):
        raise ValueError("all three retained folds must be nonempty")
    retained = {s.sample_id for s in kept_train + kept_cal}
    purged = tuple(s for s in train + cal if s.sample_id not in retained)
    return kept_train, kept_cal, test, purged


@dataclass(frozen=True, slots=True)
class Split:
    train: tuple
    calibration: tuple
    test: tuple
    purged: tuple
    calibration_start: str
    test_start: str

    def __post_init__(self):
        names = ("train", "calibration", "test", "purged")
        for field in names:
            object.__setattr__(self, field, _ordered_samples(getattr(self, field)))
        for field in ("calibration_start", "test_start"):
            object.__setattr__(self, field, _utc(getattr(self, field)))
        all_samples = _ordered_samples(self.train + self.calibration + self.test + self.purged)
        expected = _partition(all_samples, self.calibration_start, self.test_start)
        if tuple(getattr(self, field) for field in names) != expected:
            raise ValueError("invalid assignments or purge for split boundaries")

    @property
    def digest(self):
        return fingerprint(asdict(self))


def chronological_split(samples, *, calibration_start, test_start):
    """Global origin cuts: train < calibration_start <= calibration < test_start.

    Purge at or beyond next raw partition's earliest observed origin (not its
    post-purge first row). Equality is conservatively treated as overlapping.
    """
    samples = _ordered_samples(samples)
    calibration_start, test_start = _utc(calibration_start), _utc(test_start)
    return Split(*_partition(samples, calibration_start, test_start),
                 calibration_start, test_start)


@dataclass(frozen=True, slots=True)
class FeatureRevision:
    entity: str
    feature: str
    event_at: str
    available_at: str
    revision_id: str

    def __post_init__(self):
        for name in ("entity", "feature", "revision_id"):
            _id(getattr(self, name))
        for name in ("event_at", "available_at"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if self.event_at > self.available_at:
            raise ValueError("feature event follows availability")

    @property
    def key(self):
        return self.entity, self.feature, self.event_at


def audit_features(sample, selected, revision_catalog):
    """Validate selected feature revision metadata against supplied catalog.

    Future revisions may exist in catalog but may not enter selected features.
    Latest publication at cutoff wins, with equal-time ambiguity rejected.
    No assertion of source/catalog completeness, ingestion time or feature values.
    """
    if type(sample) is not Sample:
        raise ValueError("Sample required")
    catalog, selected = tuple(revision_catalog), tuple(selected)
    if not all(type(r) is FeatureRevision for r in catalog + selected):
        raise ValueError("FeatureRevision required")
    ids = [(r.key, r.revision_id) for r in catalog]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate revision key")
    if len({r.key for r in selected}) != len(selected):
        raise ValueError("duplicate feature selection")
    for row in selected:
        if row.entity != sample.entity or row.available_at > sample.origin:
            raise ValueError("future or wrong-entity feature")
        eligible = [r for r in catalog if r.key == row.key and r.available_at <= sample.origin]
        if not eligible or row not in eligible:
            raise ValueError("selected revision absent from as-of catalog")
        latest_time = max(r.available_at for r in eligible)
        latest = [r for r in eligible if r.available_at == latest_time]
        if len(latest) != 1 or latest[0] != row:
            raise ValueError("stale or ambiguous as-of feature revision")
    return fingerprint(sorted((asdict(r) for r in selected),
                              key=lambda r: (r["entity"], r["feature"], r["event_at"])))


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("SHA-256 hex digest required")
    return value


def _indexed(rows, expected_ids, *, labels):
    result = {}
    for sample_id, value in rows:
        _id(sample_id)
        if sample_id in result:
            raise ValueError("duplicate observation ID")
        result[sample_id] = _integer(value, "outcome", 0, 1) if labels else _probability(value)
    if set(result) != set(expected_ids):
        raise ValueError("observations must exactly match designated fold IDs")
    return tuple(sorted(result.items()))


@dataclass(frozen=True, slots=True)
class ResearchHoldoutView:
    protocol_id: str
    split_digest: str
    test_ids: tuple
    sealed_commitment: str


@dataclass(frozen=True, slots=True)
class FreezeReceipt:
    view: ResearchHoldoutView
    candidate_digest: str
    prediction_digest: str
    epsilon: float


class SyntheticHoldoutCustodian:
    """One freeze and one successful aggregate release per instance.

    This is an in-memory SYNTHETIC-ONLY demonstration. Python private state,
    process restarts and caller-supplied identity/IDs are not a security boundary.
    """
    def __init__(self, split, protocol_id, outcomes):
        if type(split) is not Split:
            raise ValueError("validated Split required")
        ids = tuple(sorted(s.sample_id for s in split.test))
        self._outcomes = _indexed(outcomes, ids, labels=True)
        self._salt = secrets.token_hex(32)
        commitment = fingerprint({"salt": self._salt, "outcomes": self._outcomes})
        self._view = ResearchHoldoutView(_id(protocol_id), split.digest, ids, commitment)
        self._receipt = None
        self._predictions = None
        self._released = False
        self._lock = Lock()

    def research_view(self):
        return self._view

    def freeze(self, candidate_digest, predictions, *, epsilon):
        with self._lock:
            if self._receipt is not None:
                raise ValueError("protocol already frozen")
            values = _indexed(predictions, self._view.test_ids, labels=False)
            # Validate clipping without touching holdout outcomes.
            binary_log_loss([0.5], [0], epsilon=epsilon)
            receipt = FreezeReceipt(self._view, _sha(candidate_digest),
                                    fingerprint(values), float(epsilon))
            self._predictions, self._receipt = values, receipt
            return receipt

    def release(self, receipt):
        with self._lock:
            if type(receipt) is not FreezeReceipt or self._receipt is None or receipt != self._receipt:
                raise ValueError("wrong or absent freeze receipt")
            if self._released:
                raise ValueError("holdout already released; retire protocol")
            if fingerprint({"salt": self._salt, "outcomes": self._outcomes}) != self._view.sealed_commitment:
                raise ValueError("sealed outcome commitment mismatch")
            if fingerprint(self._predictions) != receipt.prediction_digest:
                raise ValueError("frozen prediction commitment mismatch")
            p = [value for _, value in self._predictions]
            y = [value for _, value in self._outcomes]
            report = {"protocol_id": self._view.protocol_id,
                      "split_digest": self._view.split_digest,
                      "sealed_commitment": self._view.sealed_commitment,
                      "candidate_digest": receipt.candidate_digest,
                      "prediction_digest": receipt.prediction_digest,
                      "count": len(p), "brier": binary_brier(p, y),
                      "log_loss": binary_log_loss(p, y, epsilon=receipt.epsilon),
                      "epsilon": receipt.epsilon, "synthetic_only": True}
            self._released = True
            return report
