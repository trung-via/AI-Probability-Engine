"""Deterministic point-in-time features over explicit observed revisions.

Offsets are observation ranks, not calendar periods: lag 1 is the most recent
eligible observation, including an observation at origin. No forward-fill.
Lineage is exactly validation.audit_features' revision-metadata digest; it
does not authenticate values, spec, catalog completeness or actual vintage.
"""
from dataclasses import dataclass
import math
from statistics import mean, pstdev

from .validation import FeatureRevision, Sample, audit_features, _id, _utc

MAX_LAG = 10000
MAX_FEATURES = 1024


def _binary64(value):
    if type(value) not in (int, float):
        raise ValueError("finite binary64 value required")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError("finite binary64 value required") from exc
    if not math.isfinite(result) or result != value:
        raise ValueError("finite exact binary64 value required")
    return 0.0 if result == 0.0 else result


@dataclass(frozen=True, slots=True)
class FeatureRecord:
    revision: FeatureRevision
    value: float

    def __post_init__(self):
        if type(self.revision) is not FeatureRevision:
            raise ValueError("FeatureRevision required")
        object.__setattr__(self, "value", _binary64(self.value))


def _shared(entities):
    # Same explicit bounded entity contract as audit_features.
    if (type(entities) is not tuple or len(entities) > 64
            or any(type(e) is not str or not e or e != e.strip() or "*" in e
                   or len(e) > 256 for e in entities)
            or len(set(entities)) != len(entities)):
        raise ValueError("shared_entities must be a bounded tuple of distinct explicit entity IDs")
    return frozenset(entities)


def _catalog(records):
    rows = tuple(records)
    if not all(type(row) is FeatureRecord for row in rows):
        raise ValueError("FeatureRecord required")
    keys = [(row.revision.key, row.revision.revision_id) for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate revision key")
    return rows


def _series(rows, entity, feature, cutoff):
    by_event = {}
    for row in rows:
        r = row.revision
        if (r.entity, r.feature) == (entity, feature) and r.available_at <= cutoff:
            eligible = by_event.setdefault(r.event_at, [])
            if not eligible or r.available_at > eligible[0].revision.available_at:
                by_event[r.event_at] = [row]
            elif r.available_at == eligible[0].revision.available_at:
                eligible.append(row)
    if any(len(latest) != 1 for latest in by_event.values()):
        raise ValueError("ambiguous as-of feature revision")
    return tuple((by_event[event][0].revision, by_event[event][0].value)
                 for event in sorted(by_event))


def asof_series(records, *, entity, feature, cutoff, shared_entities=()):
    """Read a single explicit entity/feature's latest eligible revisions.

    Entity is the requested series (not a wildcard or sample authorization).
    Shared-entity permission is checked relative to sample.entity by
    build_causal_features; this standalone reader has no sample.
    """
    _shared(shared_entities)
    return _series(_catalog(records), _id(entity), _id(feature), _utc(cutoff))


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """Named operation; lag_diff = lag(offset) minus lag(other_offset).

    mean/median/pstdev use offset as the window width (latest w observations).
    Entity None resolves to the sample entity.
    """
    name: str
    feature: str
    operation: str
    offset: int
    other_offset: int | None = None
    entity: str | None = None

    def __post_init__(self):
        for value in (self.name, self.feature):
            _id(value)
        if self.entity is not None:
            _id(self.entity)
        if self.operation not in ("lag", "lag_diff", "mean", "median", "pstdev"):
            raise ValueError("unknown feature operation")
        if type(self.offset) is not int or not 1 <= self.offset <= MAX_LAG:
            raise ValueError("offset outside supported 1..MAX_LAG")
        if self.operation == "lag_diff":
            if type(self.other_offset) is not int or not 1 <= self.other_offset <= MAX_LAG:
                raise ValueError("lag_diff requires a second offset")
        elif self.other_offset is not None:
            raise ValueError("second offset is only for lag_diff")


def _median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    # statistics.median adds the middle pair in binary64 before division.
    # mean uses exact-ratio summation and avoids that intermediate overflow.
    return ordered[mid] if len(ordered) % 2 else mean((ordered[mid-1], ordered[mid]))


def build_causal_features(sample, records, spec, *, shared_entities=(), missing="raise"):
    """Return (named values, exact used revisions, audit-compatible digest).

    Missing="none" produces None for an unavailable feature, with no revisions
    used for that feature. Missing="raise" fails closed. Reused revisions are
    deduplicated; order is canonical by revision key, independent of input order.
    """
    if type(sample) is not Sample:
        raise ValueError("Sample required")
    allowed = _shared(shared_entities)
    rows = _catalog(records)
    specs = tuple(spec)
    if (not 1 <= len(specs) <= MAX_FEATURES
            or not all(type(s) is FeatureSpec for s in specs)
            or len({s.name for s in specs}) != len(specs)):
        raise ValueError("bounded unique named FeatureSpec required")
    if missing not in ("none", "raise"):
        raise ValueError("missing must be none or raise")
    cache, selected, result = {}, {}, {}
    for s in specs:
        entity = sample.entity if s.entity is None else s.entity
        if entity != sample.entity and entity not in allowed:
            raise ValueError("wrong-entity feature")
        key = (entity, s.feature)
        if key not in cache:
            cache[key] = _series(rows, *key, sample.origin)
        series = cache[key]
        needed = max(s.offset, s.other_offset or 0)
        if len(series) < needed:
            if missing == "raise":
                raise ValueError(f"insufficient history for {s.name}")
            result[s.name] = None
            continue
        if s.operation == "lag":
            used = (series[-s.offset],)
            value = used[0][1]
        elif s.operation == "lag_diff":
            used = (series[-s.offset], series[-s.other_offset])
            value = used[0][1] - used[1][1]
        else:
            used = series[-s.offset:]
            values = [v for _, v in used]
            try:
                value = {"mean": mean, "median": _median, "pstdev": pstdev}[s.operation](values)
            except OverflowError as exc:
                raise ValueError("nonfinite derived feature") from exc
        result[s.name] = _binary64(value)
        for revision, _ in used:
            selected[revision.key] = revision
    revisions = tuple(selected[k] for k in sorted(selected))
    digest = audit_features(sample, revisions, (r.revision for r in rows),
                            shared_entities=shared_entities)
    return result, revisions, digest
