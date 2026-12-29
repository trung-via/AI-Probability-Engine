"""Offline research adapters: quantile bounds and native accumulated rain.

No provider imports, calls, fitted-model claims or changes to default scoring.
Quantile bounds assume valid population quantiles; model calibration is UNVERIFIED.
Rain member frequency is a raw ensemble fraction, not calibrated probability.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from .archived_rain_run import ICT, UTC, RunIdentity


def _number(x, *, nonnegative=False):
    if type(x) not in (int, float, Decimal):
        raise ValueError("number required")
    # Decimal spelling preserves the existing float input convention; convert
    # to exact rationals before any arithmetic, independent of ambient context.
    x = Decimal(str(x))
    if not x.is_finite() or (nonnegative and x < 0):
        raise ValueError("invalid number")
    parts = x.as_tuple()
    # Bound representation size, not rainfall or quantile values. Otherwise a
    # malicious exponent could allocate an enormous integer on conversion.
    if len(parts.digits) > 1024 or abs(parts.exponent) > 1024:
        raise ValueError("unsupported numeric representation size")
    return Fraction(x)


@dataclass(frozen=True)
class QuantileExceedance:
    lower: Fraction
    upper: Fraction
    exact: Fraction | None
    basis: str


def quantile_exceedance_bounds(quantiles, threshold, *, nonnegative=False, zero_mass=None):
    """Conservative bounds for P(X > threshold), no interpolated tails.

    Input is a sequence of strictly increasing (level, quantile) pairs with
    nondecreasing quantile values; repeated values can express point masses.
    Under the left generalized inverse convention q(a)<=t implies F(t)>=a;
    q(a)>t implies F(t)<a. We return *closed* conservative bounds, not
    assume continuity, linearity or bounded support. Exact zero mass is an
    optional independently provided probability for nonnegative outcomes.
    Outputs are exact Fractions, independent of the Decimal context.
    Quantile-only input cannot establish calibration or a joint distribution.
    """
    if type(nonnegative) is not bool:
        raise ValueError("nonnegative must be boolean")
    t = _number(threshold)
    if not isinstance(quantiles, (tuple, list)) or not quantiles:
        raise ValueError("nonempty quantile sequence required")
    pairs = []
    previous_level = Fraction(0)
    for pair in quantiles:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("invalid quantile pair")
        a, q = _number(pair[0]), _number(pair[1], nonnegative=nonnegative)
        if not previous_level < a < 1 or (pairs and q < pairs[-1][1]):
            raise ValueError("unsorted/duplicate level or crossing quantile")
        pairs.append((a, q))
        previous_level = a
    z = None if zero_mass is None else _number(zero_mass, nonnegative=True)
    if z is not None:
        if not nonnegative or z > 1:
            raise ValueError("zero mass requires nonnegative support and probability")
        # q(a)=0 requires F(0)>=a; q(a)>0 requires F(0)<a.
        if any((q == 0 and a > z) or (q > 0 and a <= z) for a, q in pairs):
            raise ValueError("zero mass inconsistent with quantiles")
    one = Fraction(1)
    if nonnegative and t < 0:
        return QuantileExceedance(one, one, one, "DECLARED_NONNEGATIVE_SUPPORT")
    if nonnegative and t == 0 and z is not None:
        p = one - z
        return QuantileExceedance(p, p, p, "DECLARED_ZERO_MASS")
    cdf_lo = max([Fraction(0)] + [a for a, q in pairs if q <= t])
    cdf_hi = min([one] + [a for a, q in pairs if q > t])
    if z is not None and t >= 0:
        cdf_lo = max(cdf_lo, z)
    low, high = one - cdf_hi, one - cdf_lo
    return QuantileExceedance(low, high, low if low == high else None, "QUANTILE_BOUNDS_ONLY")


@dataclass(frozen=True)
class AccumulatedRain:
    """Source-decoded GRIB start/end validity times; mm (or kg/m2 water equivalent).

    The caller must bind native GRIB metadata, unit conversion, model/version,
    grid coordinate, init, member, and evidence. No inference from filename
    or interpolated endpoint cadence. start/end are explicit UTC.
    """
    start: datetime
    end: datetime
    amount_mm: Decimal | float | int | None

    def __post_init__(self):
        for t in (self.start, self.end):
            if not isinstance(t, datetime) or t.utcoffset() != timedelta(0):
                raise ValueError("explicit UTC required")
        if not self.start < self.end:
            raise ValueError("positive accumulation interval required")
        if self.amount_mm is not None:
            _number(self.amount_mm, nonnegative=True)


@dataclass(frozen=True)
class MemberRain:
    member: str
    run: RunIdentity
    records: tuple[AccumulatedRain, ...]


def _increments(run, records):
    """Deaccumulate only consecutive same-epoch records or explicit reset.

    A change of starting step at previous end is explicit new interval/reset;
    same starting step means cumulative difference. Overlap, out of order
    and negative cumulative changes are rejected. A gap is left uncovered.
    """
    if not isinstance(records, (tuple, list)):
        raise ValueError("ordered native records required")
    old = None
    for row in records:
        if not isinstance(row, AccumulatedRain) or row.start < run.init:
            raise ValueError("record outside run")
        value = None if row.amount_mm is None else _number(row.amount_mm, nonnegative=True)
        if old is None or row.start >= old[1]:
            start, amount = row.start, value
        elif row.start == old[0] and row.end > old[1]:
            start = old[1]
            amount = None if value is None or old[2] is None else value - old[2]
            if amount is not None and amount < 0:
                raise ValueError("negative cumulative change; reset metadata required")
        else:
            raise ValueError("overlapping or nonchronological native accumulation")
        if old is not None and row.end <= old[1]:
            raise ValueError("nonchronological native accumulation")
        yield start, row.end, amount
        old = row.start, row.end, value


def _strict_run(run):
    if not isinstance(run, RunIdentity):
        raise ValueError("run identity required")
    # Keep the legacy RunIdentity contract unchanged. Only this new lane
    # rejects equality because contemporaneous ordering is not established.
    RunIdentity.__post_init__(run)
    if not run.available_at < run.cutoff:
        raise ValueError("run availability must precede cutoff strictly")


def ict_daily_native_accumulation(run, records):
    """Seven local ICT calendar days from complete native intervals or None.

    No inferred temporal interpolation: a native interval crossing any
    local midnight cannot be allocated to either day. Gaps and missing
    amounts never silently become zero. A day may use hourly, 3-hourly,
    or other native accumulation provided exact boundary coverage exists.
    Daily amounts are exact Fractions; no Decimal context rounding.
    """
    _strict_run(run)
    start = datetime.combine(run.monday, datetime.min.time(), ICT).astimezone(UTC)
    if start < run.init:
        raise ValueError("window predates initialization")
    days = [start + timedelta(days=i) for i in range(8)]
    result = [Fraction(0)] * 7
    prev = start
    incomplete = False
    for a, b, x in _increments(run, records):
        if b <= start or a >= days[-1]:
            continue
        if a < start or b > days[-1] or a != prev:
            incomplete = True
        i = (a - start) // timedelta(days=1)
        if i < 0 or i > 6 or b > days[i + 1] or x is None:
            incomplete = True
        else:
            result[i] += x
        prev = b
    if incomplete or prev != days[-1]:
        return None
    return tuple(result)


@dataclass(frozen=True)
class EnsembleRainResult:
    member_ids: tuple[str, ...]
    daily_mm: tuple[tuple[Fraction, ...], ...]
    event_count: int
    probability_fraction: Fraction
    availability_kind: str
    basis: str = "RAW_ENSEMBLE_MEMBER_FREQUENCY_UNCALIBRATED"


def native_rain_week_event(run, members, expected_members):
    """P(>=3 ICT days with daily rain strictly >10 mm) by member path.

    Refuse incomplete roster or incomplete native windows. No multiplying
    daily marginals, dropping members, provider calls, or issuance effect.
    """
    if not isinstance(run, RunIdentity) or not isinstance(expected_members, (tuple, list)) or not isinstance(members, (tuple, list)):
        raise ValueError("invalid run or roster")
    _strict_run(run)
    roster = tuple(expected_members)
    if len(roster) < 2 or not all(type(i) is str and i.strip() for i in roster) or len(set(roster)) != len(roster):
        raise ValueError("invalid expected member roster")
    observed = {}
    for m in members:
        if not isinstance(m, MemberRain) or type(m.member) is not str or not m.member.strip() or m.member in observed:
            raise ValueError("invalid or duplicate member")
        if m.run != run:
            raise ValueError("switched run/model/grid/cutoff within ensemble")
        observed[m.member] = m
    if set(observed) != set(roster):
        return None
    daily = tuple(ict_daily_native_accumulation(run, observed[i].records) for i in roster)
    if any(x is None for x in daily):
        return None
    n = sum(sum(x > 10 for x in row) >= 3 for row in daily)
    return EnsembleRainResult(roster, daily, n, Fraction(n, len(roster)), run.availability_kind)
