"""R9 synthetic protocol fixture only; never issues runtime authorization."""

from contextlib import closing, contextmanager
import re
import secrets
import sqlite3
import time

from ape.core import canonical_json, fingerprint, parse_json
from ape.custody import _secure_path

_FIXTURE = "ape-r9-synthetic-v1"
_HOLD = "HOLD_R8_ENROLLMENT_REQUIRED"
_APP_ID = 0x41505239
_MAX_TTL_SECONDS = 300
_SCOPE = ("ceremony_id", "protocol_id", "policy_digest", "source_digest",
          "build_digest", "config_digest", "key_digest")
_PROFILES = {
    "fixture-valid": "SYNTHETIC_PROTOCOL_VERIFIED",
    "fixture-unknown-root": "SYNTHETIC_UNKNOWN_ROOT",
    "fixture-revoked-key": "SYNTHETIC_REVOKED_KEY",
    "fixture-verifier-unavailable": "SYNTHETIC_VERIFIER_UNAVAILABLE",
}
_MAX_REQUEST_BYTES = 2048


class FixtureRejection(ValueError):
    """Only typed/sanitized errors; do not include untrusted input."""


def _reject(code):
    raise FixtureRejection(code)


def _scope(value):
    if type(value) is not dict or set(value) != set(_SCOPE):
        _reject("R9_SCOPE_INVALID")
    for key in _SCOPE:
        pattern = r"fixture-[a-z0-9-]{1,32}" if key.endswith("_id") else r"[0-9a-f]{64}"
        if type(value[key]) is not str or re.fullmatch(pattern, value[key]) is None:
            _reject("R9_SCOPE_INVALID")
    return dict(value)


def _nonce(value):
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{32}", value) is None:
        _reject("R9_REQUEST_INVALID")
    return value


def _request(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= _MAX_REQUEST_BYTES:
        _reject("R9_REQUEST_INVALID")
    try:
        parsed = parse_json(raw.decode("ascii"))
    except (ValueError, RecursionError):
        _reject("R9_REQUEST_INVALID")
    if (type(parsed) is not dict
            or set(parsed) != {"version", "challenge_id", "nonce", "scope", "profile"}
            or parsed["version"] != _FIXTURE
            or type(parsed["profile"]) is not str
            or parsed["profile"] not in _PROFILES):
        _reject("R9_REQUEST_INVALID")
    _nonce(parsed["challenge_id"])
    _nonce(parsed["nonce"])
    _scope(parsed["scope"])
    if raw != canonical_json(parsed).encode("ascii"):
        _reject("R9_REQUEST_INVALID")
    return parsed


class SyntheticChallengeLedger:
    """Rehearse single consumption in a private, disposable SQLite DB.

    No deployment CLI, actual attestation evidence or independent claim. The
    configured policy is a verifier-side pin for this instance, not evidence
    of policy ownership. Direct DB access, restoration and trusted clocks are
    outside this fixture.
    """

    def __init__(self, path, *, policy_digest, clock=None):
        if type(policy_digest) is not str or re.fullmatch(r"[0-9a-f]{64}", policy_digest) is None:
            _reject("R9_SCOPE_INVALID")
        self._policy = policy_digest
        self._clock = clock if clock is not None else lambda: int(time.time())
        try:
            self._path = _secure_path(path)
        except (OSError, ValueError, RuntimeError, TypeError):
            _reject("R9_FIXTURE_STORAGE_UNAVAILABLE")
        with self._transaction() as connection:
            app_id = connection.execute("PRAGMA application_id").fetchone()[0]
            if app_id == 0:
                existing = connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
                if existing is not None:
                    _reject("R9_FIXTURE_DATABASE_MISMATCH")
                connection.execute(
                    "CREATE TABLE r9_challenges (id TEXT PRIMARY KEY, nonce TEXT NOT NULL UNIQUE, "
                    "scope TEXT NOT NULL, issued INTEGER NOT NULL, expires INTEGER NOT NULL, "
                    "request_digest TEXT, receipt TEXT)"
                )
                connection.execute(f"PRAGMA application_id={_APP_ID}")
            elif app_id != _APP_ID:
                _reject("R9_FIXTURE_DATABASE_MISMATCH")

    @contextmanager
    def _transaction(self):
        try:
            with closing(sqlite3.connect(self._path, timeout=5, isolation_level=None)) as connection:
                connection.execute("PRAGMA synchronous=FULL")
                connection.execute("BEGIN IMMEDIATE")
                try:
                    yield connection
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
        except (sqlite3.Error, OSError):
            _reject("R9_FIXTURE_STORAGE_UNAVAILABLE")

    def _now(self):
        current = self._clock()
        if type(current) is not int or not 0 <= current <= 2**62:
            _reject("R9_CLOCK_UNAVAILABLE")
        return current

    def _pinned_scope(self, scope):
        scope = _scope(scope)
        if scope["policy_digest"] != self._policy:
            _reject("R9_POLICY_MISMATCH")
        return scope

    def issue(self, scope, *, ttl_seconds=60):
        scope = self._pinned_scope(scope)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= _MAX_TTL_SECONDS:
            _reject("R9_TTL_INVALID")
        challenge_id, nonce = secrets.token_hex(16), secrets.token_hex(16)
        with self._transaction() as connection:
            now = self._now()
            expires = now + ttl_seconds
            connection.execute("INSERT INTO r9_challenges VALUES(?,?,?,?,?,NULL,NULL)",
                               (challenge_id, nonce, canonical_json(scope), now, expires))
        return {"version": _FIXTURE, "challenge_id": challenge_id, "nonce": nonce,
                "scope": scope, "issued_at": now, "expires_at": expires,
                "runtime_status": _HOLD, "authorization": False}

    def consume(self, raw):
        parsed = _request(raw)
        scope = self._pinned_scope(parsed["scope"])
        request_digest = fingerprint(parsed)
        identifier = parsed["challenge_id"]
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT nonce, scope, issued, expires, request_digest, receipt "
                "FROM r9_challenges WHERE id=?", (identifier,)
            ).fetchone()
            if row is None:
                _reject("R9_CHALLENGE_UNKNOWN")
            nonce, stored_scope, issued, expires, previous_digest, receipt = row
            if parsed["nonce"] != nonce or canonical_json(scope) != stored_scope:
                _reject("R9_BINDING_MISMATCH")
            if previous_digest is not None:
                if request_digest != previous_digest:
                    _reject("R9_CONFLICTING_REPLAY")
                # This is immutable readback; the expired receipt stays non-authorizing.
                return parse_json(receipt)
            now = self._now()
            if not issued <= now < expires:
                _reject("R9_CHALLENGE_OUTSIDE_WINDOW")
            result = {
                "version": _FIXTURE, "challenge_id": identifier,
                "scope_digest": fingerprint(scope), "request_digest": request_digest,
                "fixture_result": _PROFILES[parsed["profile"]],
                "consumed_at": now, "expires_at": expires,
                "runtime_status": _HOLD, "authorization": False,
            }
            # Transient unavailability is not a decision and consumes nothing.
            if parsed["profile"] == "fixture-verifier-unavailable":
                _reject("R9_SYNTHETIC_VERIFIER_UNAVAILABLE")
            connection.execute(
                "UPDATE r9_challenges SET request_digest=?, receipt=? WHERE id=?",
                (request_digest, canonical_json(result), identifier),
            )
            return result
