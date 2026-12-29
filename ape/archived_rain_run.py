"""Offline, retrospective run-bound rain paths; no provider calls or live forecast."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import math

UTC = timezone.utc
ICT = timezone(timedelta(hours=7))
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class RunIdentity:
    model: str
    init: datetime
    available_at: datetime  # observed archive receipt or explicitly labelled proxy
    availability_kind: str
    cutoff: datetime
    monday: date
    coordinate: tuple[float, float]

    def __post_init__(self):
        for t in (self.init, self.available_at, self.cutoff):
            if not isinstance(t, datetime) or t.utcoffset() != timedelta(0):
                raise ValueError("run times require explicit UTC")
        if (
            type(self.model) is not str or not self.model.strip() or self.availability_kind not in ("OBSERVED", "PROXY")
            or not self.init <= self.available_at <= self.cutoff
            or type(self.monday) is not date or self.monday.weekday() != 0
            or self.cutoff > datetime.combine(self.monday, datetime.min.time(), ICT)
            or type(self.coordinate) is not tuple or len(self.coordinate) != 2
            or not all(type(v) in (int,float) and math.isfinite(v) for v in self.coordinate)
            or not -90 <= self.coordinate[0] <= 90 or not -180 <= self.coordinate[1] <= 180
        ):
            raise ValueError("invalid retrospective run identity")


def _amount(value):
    if value is None:
        return None
    if type(value) not in (int, float, Decimal):
        raise ValueError("invalid rain amount")
    x = Decimal(str(value))
    if not x.is_finite() or x < 0:
        raise ValueError("invalid rain amount")
    return x


def single_run_hourly(raw, run):
    """Decode documented preceding-hour rain, not accumulation since init.

    Model ID/availability derive from the pinned request/receipt supplied by
    caller, not from the provider JSON (which does not echo them). API
    hourly endpoints may be interpolated by the provider; this does not
    authenticate native model cadence or a publication timestamp.
    """
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate JSON key")
            out[k] = v
        return out
    j = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)
    if (
        j["timezone"] != "GMT" or type(j["utc_offset_seconds"]) is not int or j["utc_offset_seconds"] != 0
        or j["hourly_units"] != {"time": "iso8601", "rain": "mm"}
        or any(type(j[k]) not in (int,float,Decimal) for k in ("latitude","longitude"))
        or (float(j["latitude"]), float(j["longitude"])) != run.coordinate
    ):
        raise ValueError("source identity mismatch")
    ts, vals = j["hourly"]["time"], j["hourly"]["rain"]
    if type(ts) is not list or type(vals) is not list or not ts or len(ts) != len(vals):
        raise ValueError("mismatched time/value arrays")
    rows = {}
    for i, (t, v) in enumerate(zip(ts, vals)):
        end = datetime.fromisoformat(t)
        if end.tzinfo is not None or end.replace(tzinfo=UTC) != run.init + i * HOUR:
            raise ValueError("run timestamps not contiguous at hourly resolution")
        rows[end.replace(tzinfo=UTC)] = _amount(v)
    return rows


def ict_week_daily(run, rows):
    """Seven exact local days of 24 preceding-hour values, else abstain."""
    start = datetime.combine(run.monday, datetime.min.time(), ICT).astimezone(UTC)
    if start < run.init:
        raise ValueError("window begins before run initialization")
    values = []
    for day in range(7):
        hourly = [_amount(rows.get(start + (24 * day + h) * HOUR))
                  for h in range(1, 25)]
        if any(v is None for v in hourly):
            return None
        values.append(sum(hourly, Decimal(0)))
    return tuple(values)


def ensemble_week_probability(run, members, expected_members):
    """Same-run trajectories; return None if roster or window incomplete.

    Input member map values are (RunIdentity, preceding-hour amount map);
    no reconstruction, independent-day multiplication, or dropping bad
    members. A singleton deterministic forecast is not an ensemble. Caller
    must independently verify native hourly cadence and actual member IDs;
    interpolated single-run API endpoints do not establish this evidence.
    """
    if type(expected_members) not in (list,tuple) or type(members) is not dict:
        raise ValueError("invalid ensemble roster type")
    ids = tuple(expected_members)
    if (len(ids) < 2 or len(ids) != len(set(ids))
        or not all(isinstance(i, str) and i for i in ids)):
        raise ValueError("invalid ensemble roster")
    if set(members) != set(ids):
        return None
    event_count = 0
    for member in ids:
        member_run, rows = members[member]
        if member_run != run:
            raise ValueError("switched model/run/window within ensemble")
        daily = ict_week_daily(run, rows)
        if daily is None:
            return None
        event_count += sum(x >= 1 for x in daily) >= 3
    return event_count / len(ids)

