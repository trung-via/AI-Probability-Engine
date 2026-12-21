"""Exploratory HOSE session endpoints from caller-supplied local metadata only."""

from datetime import date, timedelta
import re

from .core import fingerprint, timestamp
from .validation import Sample

VERSION = "APE.HOSESessionMap.v1"
ENTITY = "HOSE:VN_INDEX_PRICE_INDEX"
RIGHTS_SCOPE = "LOCAL_EXPLORATORY_ANALYSIS_ONLY"
MAX_SESSIONS = 20_000
_KEYS = {"version", "entity", "timezone", "calendar_version", "calendar_ref", "calendar_sha256",
         "rights_scope", "rights_evidence_ref", "observations_sha256"}


def _native(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def _reference(value):
    return _native(value, r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _utc(value):
    if not _native(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z"):
        raise ValueError("known UTC Z time required")
    return timestamp(value)


def _local_date(value):
    # This adapter is deliberately restricted to modern UTC+07 Vietnam sessions.
    return (value + timedelta(hours=7)).date()


def _shape(value, keys):
    return type(value) is dict and all(type(k) is str for k in value) and set(value) == keys


def _inputs(manifest, calendar, observations):
    if not _shape(manifest, _KEYS):
        raise ValueError("invalid manifest fields")
    for field, constant in (("version", VERSION), ("entity", ENTITY),
                            ("timezone", "Asia/Ho_Chi_Minh"), ("rights_scope", RIGHTS_SCOPE)):
        if type(manifest[field]) is not str or manifest[field] != constant:
            raise ValueError("unsupported identity, timezone, or rights scope")
    if not all(_reference(manifest[k]) for k in ("calendar_version", "calendar_ref", "rights_evidence_ref")):
        raise ValueError("explicit calendar and rights references required")
    if type(calendar) is not list or not 1 <= len(calendar) <= MAX_SESSIONS:
        raise ValueError("bounded calendar required")
    if type(observations) is not list or len(observations) > len(calendar):
        raise ValueError("bounded original observation catalog required")
    dates, closes = [], {}
    last_date = None
    last_close = None
    for row in calendar:
        if not _shape(row, {"session", "close_at"}) or not _native(row["session"], r"[0-9]{4}-[0-9]{2}-[0-9]{2}"):
            raise ValueError("invalid calendar row")
        name = row["session"]
        session = date.fromisoformat(name)
        close = _utc(row["close_at"])
        if (session.year < 2000 or _local_date(close) != session
                or (last_date is not None and (session <= last_date or close <= last_close))):
            raise ValueError("calendar order or local date mismatch")
        last_date, last_close = session, close
        dates.append(name)
        closes[name] = close
    published = {}
    for row in observations:
        if (not _shape(row, {"session", "available_at", "source_ref"})
                or type(row["session"]) is not str or not _reference(row["source_ref"])):
            raise ValueError("invalid original observation metadata")
        name = row["session"]
        if name not in closes or name in published:
            raise ValueError("unknown session or duplicate original observation")
        at = row["available_at"]
        publication = _utc(at) if at is not None else None
        if publication is not None and publication < closes[name]:
            raise ValueError("publication precedes actual close")
        published[name] = publication
    for field, content in (("calendar_sha256", calendar), ("observations_sha256", observations)):
        if not _native(manifest[field], r"[0-9a-f]{64}") or fingerprint(content) != manifest[field]:
            raise ValueError("declared input digest mismatch")
    return dates, closes, published


def map_target(manifest, calendar, observations, *, origin_session, prediction_cutoff, horizon):
    """Return a metadata-only result and eligible Sample (or None); no actual label."""
    if type(horizon) is not int or horizon not in (1, 5):
        raise ValueError("only one or five exchange sessions supported")
    dates, closes, published = _inputs(manifest, calendar, observations)
    if type(origin_session) is not str or origin_session not in closes:
        raise ValueError("origin not in declared calendar")
    cutoff = _utc(prediction_cutoff)
    if cutoff < closes[origin_session] or _local_date(cutoff).isoformat() != origin_session:
        raise ValueError("prediction cutoff must be after close on the origin's local date")
    index = dates.index(origin_session) + horizon
    result = {"version": VERSION, "evidence_type": "EXPLORATORY_SESSION_METADATA_ONLY",
              "manifest_sha256": fingerprint(manifest), "origin_session": origin_session,
              "prediction_cutoff": prediction_cutoff, "target_session": None, "horizon": horizon,
              "rights_independently_verified": False, "calendar_independently_verified": False,
              "publication_independently_verified": False, "g07": "WAIT"}

    def stop(reason):
        return {**result, "status": reason}, None

    if index >= len(dates):
        return stop("TARGET_OUTSIDE_DECLARED_CALENDAR")
    target = dates[index]
    result["target_session"] = target
    result["missing_interior_publications"] = sum(
        published.get(day) is None for day in dates[index - horizon + 1:index])
    origin_available = published.get(origin_session)
    if origin_available is None:
        return stop("ORIGIN_PUBLICATION_UNKNOWN")
    if origin_available > cutoff:
        return stop("ORIGIN_NOT_AVAILABLE_AT_CUTOFF")
    available = published.get(target)
    if available is None:
        return stop("TARGET_PUBLICATION_UNKNOWN")
    if closes[target] <= cutoff or available <= cutoff:
        return stop("TARGET_ALREADY_REACHED_AT_CUTOFF")
    sample = Sample(f"{ENTITY}:{origin_session}:{horizon}", ENTITY, prediction_cutoff,
                    closes[target].isoformat(), available.isoformat())
    return {**result, "status": "ELIGIBLE_ASSERTED_METADATA"}, sample
