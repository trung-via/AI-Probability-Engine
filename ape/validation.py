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
class RollingOriginFold:
    """Canonical retained/purged split plus embargoed sample metadata."""
    split: Split
    embargoed: tuple


def rolling_origin_splits(samples, *, train_origins, calibration_origins, test_origins,
                          step_origins=None, expanding=True, embargo_origins=0,
                          embargo_duration=None):
    """Yield chronological folds measured in distinct UTC sample origins.

    All equal origins stay together. Expanding train uses the first origin;
    sliding train keeps the specified width. Cal/test widths are fixed raw
    windows; step defaults to test width and cannot create test overlap.
    Before both cal and test, count embargo starts at the first of the last
    k raw predecessor origins; duration embargo starts that duration before
    the next raw origin. Use the earliest active cutoff, and exclude all
    predecessor origins and labels available at or after it. Record these
    removals as embargoed, including any that would also be purged. Without
    embargo the original label-availability purge is unchanged. Fixed raw
    windows never shift; a degenerate scheduled fold raises.
    """
    from datetime import timedelta

    samples = _ordered_samples(samples)
    origins = []
    boundaries = []
    for i, sample in enumerate(samples):
        if not origins or origins[-1] != sample.origin:
            origins.append(sample.origin)
            boundaries.append(i)
    boundaries.append(len(samples))
    count = len(origins)
    for name, value in (("train origins", train_origins), ("calibration origins", calibration_origins),
                        ("test origins", test_origins)):
        _integer(value, name, 1, count)
    if type(expanding) is not bool:
        raise ValueError("expanding must be a bool")
    total_width = train_origins + calibration_origins + test_origins
    if total_width > count:
        raise ValueError("not enough distinct origins for one rolling fold")
    step = test_origins if step_origins is None else _integer(step_origins, "step origins", test_origins, count)
    _integer(embargo_origins, "embargo origins", 0, min(train_origins, calibration_origins) - 1)
    if embargo_duration is not None and (type(embargo_duration) is not timedelta or embargo_duration < timedelta(0)):
        raise ValueError("embargo duration must be a nonnegative timedelta")
    times = [timestamp(origin) for origin in origins] if embargo_duration else ()
    availability = [timestamp(s.label_available_at) for s in samples] if times else ()

    def predecessor(start, end):
        first, stop = boundaries[start], boundaries[end]
        count_cutoff = origins[end - embargo_origins] if embargo_origins else None
        if count_cutoff is None and not times:
            return samples[first:stop], ()
        kept, embargoed = [], []
        for i in range(first, stop):
            row = samples[i]
            # Sample requires label availability strictly after origin, so
            # this also excludes each origin inside the embargo gap. Time
            # differences avoid datetime underflow for very long durations.
            blocked = ((count_cutoff is not None and row.label_available_at >= count_cutoff)
                       or (times and times[end] - availability[i] <= embargo_duration))
            (embargoed if blocked else kept).append(row)
        if not kept:
            raise ValueError("embargo empties a rolling predecessor fold")
        return tuple(kept), tuple(embargoed)

    for offset in range(0, count - total_width + 1, step):
        start = 0 if expanding else offset
        cal = offset + train_origins
        test = cal + calibration_origins
        end = test + test_origins
        train, embargo_train = predecessor(start, cal)
        calibration, embargo_calibration = predecessor(cal, test)
        chosen = train + calibration + samples[boundaries[test]:boundaries[end]]
        yield RollingOriginFold(chronological_split(chosen, calibration_start=origins[cal],
                                                    test_start=origins[test]),
                                embargo_train + embargo_calibration)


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


def audit_features(sample, selected, revision_catalog, *, shared_entities=()):
    """Validate selected feature revision metadata against supplied catalog.

    Future revisions may exist in catalog but may not enter selected features.
    Latest publication at cutoff wins, with equal-time ambiguity rejected.
    Explicit shared entities have identical as-of checks; there is no wildcard.
    No assertion of source/catalog completeness, ingestion time or feature values.
    """
    if type(sample) is not Sample:
        raise ValueError("Sample required")
    if (type(shared_entities) is not tuple or len(shared_entities) > 64 or
            any(type(e) is not str or not e or e != e.strip() or "*" in e or len(e) > 256
                for e in shared_entities) or len(set(shared_entities)) != len(shared_entities)):
        raise ValueError("shared_entities must be a bounded tuple of distinct explicit entity IDs")
    catalog, selected = tuple(revision_catalog), tuple(selected)
    # Check every object's type before structural error precedence, as before.
    if not all(type(r) is FeatureRevision for r in catalog + selected):
        raise ValueError("FeatureRevision required")
    by_key = {}
    for revision in catalog:
        revisions = by_key.setdefault(revision.key, {})
        if revision.revision_id in revisions:
            raise ValueError("duplicate revision key")
        revisions[revision.revision_id] = revision
    keys = tuple(r.key for r in selected)
    if len(set(keys)) != len(selected):
        raise ValueError("duplicate feature selection")
    allowed = frozenset(shared_entities)
    for row, key in zip(selected, keys):
        if ((row.entity != sample.entity and (not allowed or row.entity not in allowed))
                or row.available_at > sample.origin):
            raise ValueError("future or wrong-entity feature")
        eligible = [r for r in by_key.get(key, {}).values() if r.available_at <= sample.origin]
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
