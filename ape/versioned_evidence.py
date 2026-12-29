"""Offline, append-only version evidence. Time claims require external evidence.

No network, persistence, forecasting or ledger effect. A VERIFIED tag denotes a
source-backed publication assertion by the caller, not independently verified
custody. All as-of modes exclude equality because ordering at the cutoff is unknown.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re

AS_PUBLISHED = "AS_PUBLISHED"
AS_OBSERVED = "AS_OBSERVED"
LATEST_REVISED = "LATEST_REVISED"
MODES = (AS_PUBLISHED, AS_OBSERVED, LATEST_REVISED)
STATUS = ("VERIFIED", "PROXY", "UNKNOWN")
KINDS = ("OBSERVATION", "FORECAST", "LABEL")

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)")
_SHA = re.compile(r"[0-9a-f]{64}")


def utc(value, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or _ISO.fullmatch(value) is None or value.endswith("-00:00"):
        raise ValueError("strict timezone-aware ISO timestamp required")
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.tzinfo is None or t.utcoffset() is None:
            raise ValueError("timezone required")
        return t.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid timestamp") from exc


def canonical_time(value, *, nullable=False):
    t = utc(value, nullable=nullable)
    return None if t is None else t.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _text(value, field, *, nullable=False):
    if value is None and nullable:
        return
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or len(value) > 2048 or any(ord(ch) < 32 for ch in value)):
        raise ValueError(f"invalid {field}")


@dataclass(frozen=True)
class VersionRecord:
    source: str
    series: str
    site: str
    event_time: str
    valid_time: str
    issued_at: str | None
    published_at: str | None
    first_seen_at: str | None
    revision_id: str
    supersedes: str | None
    content_hash: str
    evidence_ref: str | None
    availability_status: str
    unit: str
    kind: str
    value: int | float | None
    label_mature_at: str | None = None

    def __post_init__(self):
        for field in ("source", "series", "site", "revision_id", "unit"):
            _text(getattr(self, field), field)
        for field in ("supersedes", "evidence_ref"):
            _text(getattr(self, field), field, nullable=True)
        if self.supersedes == self.revision_id:
            raise ValueError("self-supersedes")
        if not isinstance(self.content_hash, str) or _SHA.fullmatch(self.content_hash) is None:
            raise ValueError("exact source content SHA256 required")
        if self.availability_status not in STATUS or self.kind not in KINDS:
            raise ValueError("invalid availability_status/kind")
        try:
            valid_number = self.value is None or (
                type(self.value) in (int, float) and math.isfinite(self.value))
        except OverflowError:
            valid_number = False
        if not valid_number:
            raise ValueError("finite numeric or explicit null value required")
        for field in ("event_time", "valid_time", "issued_at", "published_at", "first_seen_at",
                      "label_mature_at"):
            object.__setattr__(self, field, canonical_time(getattr(self, field),
                nullable=field not in ("event_time", "valid_time")))
        if self.availability_status == "VERIFIED" and (
                self.published_at is None or self.evidence_ref is None):
            raise ValueError("VERIFIED requires source publication time and evidence")
        if (self.first_seen_at is not None or self.published_at is not None) and self.evidence_ref is None:
            raise ValueError("time claim requires evidence ref")
        if self.published_at and self.first_seen_at and self.published_at > self.first_seen_at:
            raise ValueError("seen before asserted publication")
        if self.issued_at and self.published_at and self.issued_at > self.published_at:
            raise ValueError("published before issue")
        if self.issued_at and self.first_seen_at and self.issued_at > self.first_seen_at:
            raise ValueError("seen before issue")
        if self.kind == "FORECAST":
            if self.issued_at is None or self.issued_at > self.valid_time:
                raise ValueError("forecast needs issue no later than valid time")
            if self.label_mature_at is not None:
                raise ValueError("forecast is not a mature label")
        else:
            end = max(self.event_time, self.valid_time)
            for field in ("issued_at", "published_at", "first_seen_at"):
                moment = getattr(self, field)
                if moment is not None and moment < end:
                    raise ValueError(f"{field} before actual event/valid time")
            if self.kind == "LABEL":
                if self.label_mature_at is None or self.label_mature_at < end:
                    raise ValueError("label maturity required after actual event/valid time")
            elif self.label_mature_at is not None:
                raise ValueError("maturity belongs only to labels")

    @property
    def key(self):
        return (self.source, self.series, self.site, self.event_time, self.valid_time)

    @property
    def fingerprint(self):
        raw = json.dumps(asdict(self), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
        return sha256(raw).hexdigest()


@dataclass(frozen=True)
class VersionQueryResult:
    mode: str
    cutoff: str
    record: VersionRecord | None
    reason: str
    eligible_for_as_of: bool
    availability_basis: str


class VersionStore:
    """Immutable record contents; only append/reconcile, no overwrite or delete.

    Per-key versions form a linear explicit chain. Ingestion is ordered by revision
    lineage, not by observed time; a delayed download of an older source is allowed.
    The content SHA identifies the source artifact; fingerprint binds all record fields.
    """
    def __init__(self, records=()):
        self._chains = {}
        for record in records:
            self.append(record)

    def append(self, record):
        if type(record) is not VersionRecord:
            raise ValueError("VersionRecord required")
        chain = self._chains.get(record.key, ())
        for old in chain:
            if old.revision_id == record.revision_id:
                if old.fingerprint != record.fingerprint:
                    raise ValueError("revision ID conflict")
                return False
        if chain:
            tail = chain[-1]
            if record.supersedes != tail.revision_id:
                raise ValueError("revision must extend current same-key tail")
            if record.kind != tail.kind or record.unit != tail.unit:
                raise ValueError("revision changes kind/unit")
            times = [r.published_at for r in chain if r.published_at is not None]
            if record.published_at is not None and times and record.published_at <= max(times):
                raise ValueError("publication order ambiguous or reversed")
        elif record.supersedes is not None:
            raise ValueError("missing predecessor in same key")
        self._chains[record.key] = chain + (record,)
        return True

    @staticmethod
    def _key(key):
        if not isinstance(key, (tuple, list)) or len(key) != 5:
            raise ValueError("key must be source, series, site, event_time, valid_time")
        for value in key[:3]:
            _text(value, "query key")
        return (*key[:3], canonical_time(key[3]), canonical_time(key[4]))

    def history(self, key):
        return self._chains.get(self._key(key), ())

    def query(self, key, cutoff, mode=AS_PUBLISHED):
        if mode not in MODES:
            raise ValueError("invalid query mode")
        cutoff = canonical_time(cutoff)
        chain = self.history(key)
        if not chain:
            reason = "NO_RECORD" if mode == LATEST_REVISED else "NO_ELIGIBLE_VERSION"
            return VersionQueryResult(mode, cutoff, None, reason, False, "UNKNOWN")
        if mode == LATEST_REVISED:
            return VersionQueryResult(mode, cutoff, chain[-1], "SENSITIVITY_ONLY",
                                      False, "LATEST_REVISED")
        for r in reversed(chain):
            if mode == AS_PUBLISHED:
                available = r.published_at
                if r.availability_status != "VERIFIED":
                    continue
                basis = "VERIFIED"
            else:
                available = r.first_seen_at
                basis = "OBSERVED_RECEIPT"
            if available is None or available >= cutoff:
                continue
            if r.issued_at is not None and r.issued_at >= cutoff:
                continue
            if r.kind != "FORECAST" and max(r.event_time, r.valid_time) >= cutoff:
                continue
            if r.kind == "LABEL" and r.label_mature_at >= cutoff:
                continue
            return VersionQueryResult(mode, cutoff, r, "MATCH", True, basis)
        return VersionQueryResult(mode, cutoff, None, "NO_ELIGIBLE_VERSION", False, "UNKNOWN")
