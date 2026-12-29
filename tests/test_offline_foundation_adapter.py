from datetime import date, datetime, timedelta, timezone
from dataclasses import replace
from decimal import Decimal, Inexact, Rounded, localcontext
from fractions import Fraction
import unittest

from ape.archived_rain_run import RunIdentity
from ape.offline_foundation_adapter import (
    AccumulatedRain, MemberRain, ict_daily_native_accumulation,
    native_rain_week_event, quantile_exceedance_bounds,
)


class QuantileBoundsTests(unittest.TestCase):
    def test_tails_are_bounds_not_invented_exact_p(self):
        q = [(0.1, 0), (0.5, 3), (0.9, 10)]
        middle = quantile_exceedance_bounds(q, 3)
        self.assertEqual((middle.lower, middle.upper, middle.exact),
                         (Decimal("0.1"), Decimal("0.5"), None))
        below = quantile_exceedance_bounds(q, -1)
        self.assertEqual((below.lower, below.upper), (Decimal("0.9"), Decimal(1)))
        above = quantile_exceedance_bounds(q, 20)
        self.assertEqual((above.lower, above.upper), (Decimal(0), Decimal("0.1")))

    def test_zero_mass_and_repeated_quantiles(self):
        q = [(0.1, 0), (0.5, 0), (0.9, 10)]
        self.assertEqual(quantile_exceedance_bounds(q, 0, nonnegative=True).exact, None)
        self.assertEqual(quantile_exceedance_bounds(q, 0, nonnegative=True, zero_mass=0.6).exact,
                         Decimal("0.4"))
        self.assertEqual(quantile_exceedance_bounds(q, -1, nonnegative=True).exact, Decimal(1))
        for z in (0.4, 0.9):
            with self.assertRaises(ValueError):
                quantile_exceedance_bounds(q, 0, nonnegative=True, zero_mass=z)

    def test_crossing_or_invalid_not_silently_repaired(self):
        for q in ([(0.5, 5), (0.9, 4)], [(0.9, 1), (0.5, 1)],
                  [(0.5, 1), (0.5, 2)], [(0, 1)], [(1, 2)], [(True, 1)],
                  [(0.9, float("nan"))], [], [(0.5, True)]):
            with self.subTest(q=q), self.assertRaises(ValueError):
                quantile_exceedance_bounds(q, 0)
        with self.assertRaises(ValueError):
            quantile_exceedance_bounds([(0.5, -1)], 0, nonnegative=True)
        with self.assertRaises(ValueError):
            quantile_exceedance_bounds([(0.5, 0)], 0, zero_mass=0.5)

    def test_high_precision_quantile_bounds_do_not_round_inward(self):
        a = Decimal("0.10000000000000000000000000001")
        z = Decimal("0.60000000000000000000000000001")
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.traps[Inexact] = True
            ctx.traps[Rounded] = True
            b = quantile_exceedance_bounds([(a, 1), (Decimal("0.9"), 2)], 0)
            self.assertEqual(b.lower, 1-Fraction(a))
            self.assertEqual(b.upper, 1)
            b = quantile_exceedance_bounds([(a, 0), (Decimal("0.9"), 2)], 0)
            self.assertEqual(b.upper, 1-Fraction(a))
            b = quantile_exceedance_bounds([(a, 0), (Decimal("0.9"), 2)], 0,
                                           nonnegative=True, zero_mass=z)
            self.assertEqual(b.exact, 1-Fraction(z))

    def test_oversized_numeric_exponents_refused_without_conversion(self):
        for x in (Decimal("1e100000000"), Decimal("1e-100000000"), Decimal("sNaN")):
            with self.assertRaises(ValueError):
                quantile_exceedance_bounds([(0.5, x)], 0)

    def test_known_discrete_distribution_is_inside_all_bounds(self):
        values = [Decimal(0), Decimal(3), Decimal(10), Decimal(20)]
        masses = [Decimal("0.4"), Decimal("0.2"), Decimal("0.3"), Decimal("0.1")]
        levels = [Decimal(i) / 10 for i in range(1, 10)]
        q = [(a, next(v for i, v in enumerate(values) if sum(masses[:i+1]) >= a))
             for a in levels]
        for t in range(-1, 22):
            true = sum(m for v, m in zip(values, masses) if v > t)
            b = quantile_exceedance_bounds(q, t, nonnegative=True, zero_mass=masses[0])
            self.assertLessEqual(b.lower, true)
            self.assertGreaterEqual(b.upper, true)


class NativeRainTests(unittest.TestCase):
    def setUp(self):
        # Monday local midnight = Sunday 17 UTC. All values are synthetic.
        self.start = datetime(2025, 1, 5, 17, tzinfo=timezone.utc)
        self.run = RunIdentity("FIXTURE", self.start - timedelta(hours=5),
                               self.start - timedelta(hours=1), "PROXY",
                               self.start, date(2025, 1, 6), (10.75, 106.75))

    def path(self, daily, *, cumulative=False, reset_day=None):
        result = []
        begin = self.start
        running = Decimal(0)
        for i, amount in enumerate(daily):
            a = self.start + timedelta(days=i)
            if cumulative:
                if i == reset_day:
                    begin, running = a, Decimal(0)
                running += Decimal(amount)
                result.append(AccumulatedRain(begin, a+timedelta(days=1), running))
            else:
                result.append(AccumulatedRain(a, a+timedelta(days=1), amount))
        return tuple(result)

    def test_deaccumulate_and_reset(self):
        expected = tuple(map(Decimal, [11, 0, 12, 10, 0, 13, 0]))
        for cum, reset in ((False, None), (True, None), (True, 3)):
            actual = ict_daily_native_accumulation(self.run, self.path(expected, cumulative=cum, reset_day=reset))
            self.assertEqual(actual, expected)

    def test_native_three_hours_matches_daily(self):
        rows = tuple(AccumulatedRain(self.start+timedelta(hours=3*i),
                                     self.start+timedelta(hours=3*(i+1)), 2) for i in range(56))
        self.assertEqual(ict_daily_native_accumulation(self.run, rows), (Decimal(16),)*7)

    def test_standard_utc_three_hour_grid_cannot_align_ict_midnight(self):
        # Realistic coarse cadence starts on a 00/06/12/18 UTC cycle, not at 17 UTC.
        rows = tuple(AccumulatedRain(self.run.init+timedelta(hours=3*i),
                                     self.run.init+timedelta(hours=3*(i+1)), 2) for i in range(60))
        self.assertIsNone(ict_daily_native_accumulation(self.run, rows))
        # Native 1-hour intervals can exactly cover ICT days, no interpolation.
        hourly = tuple(AccumulatedRain(self.run.init+timedelta(hours=i),
                                       self.run.init+timedelta(hours=i+1), 2) for i in range(173))
        self.assertEqual(ict_daily_native_accumulation(self.run, hourly), (Decimal(48),)*7)

    def test_midnight_cross_and_gaps_abstain(self):
        # Complete 7-day span but a 2h segment straddles a local midnight.
        rows = (AccumulatedRain(self.start, self.start+timedelta(hours=23), 4),
                AccumulatedRain(self.start+timedelta(hours=23), self.start+timedelta(hours=25), 2),
                AccumulatedRain(self.start+timedelta(hours=25), self.start+timedelta(days=2), 4))
        rows += self.path([0]*7)[2:]
        self.assertIsNone(ict_daily_native_accumulation(self.run, rows))
        rows = self.path([1]*7)
        self.assertIsNone(ict_daily_native_accumulation(self.run, rows[:3]+rows[4:]))
        m = AccumulatedRain(rows[2].start, rows[2].end, None)
        self.assertIsNone(ict_daily_native_accumulation(self.run, rows[:2]+(m,)+rows[3:]))

    def test_negative_cumulative_decline_and_overlaps_reject(self):
        row = AccumulatedRain(self.start, self.start+timedelta(days=1), 5)
        decline = AccumulatedRain(self.start, self.start+timedelta(days=2), 2)
        overlap = AccumulatedRain(self.start+timedelta(hours=23), self.start+timedelta(days=2), 7)
        for r in (decline, overlap, row):
            with self.assertRaises(ValueError):
                ict_daily_native_accumulation(self.run, (row, r))

    def test_identical_marginals_can_have_different_event_probability(self):
        # Two ensembles have equal daily wet marginal (1/2 first four days),
        # but different member dependence and hence different week event.
        a = [(11,11,11,11,0,0,0), (0,0,0,0,0,0,0)]
        b = [(11,11,0,0,0,0,0), (0,0,11,11,0,0,0)]
        def run(rows):
            m = [MemberRain(str(i), self.run, self.path(x)) for i,x in enumerate(rows)]
            return native_rain_week_event(self.run, m, ("0","1"))
        r1, r2 = run(a), run(b)
        self.assertEqual(r1.probability_fraction, Fraction(1,2))
        self.assertEqual(r2.probability_fraction, Fraction(0,1))
        self.assertEqual([sum(x > 10 for x in day) for day in zip(*r1.daily_mm)],
                         [sum(x > 10 for x in day) for day in zip(*r2.daily_mm)])

    def test_exact_ten_is_not_exceedance_and_roster_required(self):
        members = [MemberRain("a",self.run,self.path([10,10,11,11,0,0,0])),
                   MemberRain("b",self.run,self.path([11,11,11,0,0,0,0]))]
        self.assertEqual(native_rain_week_event(self.run, members, ("a","b")).probability_fraction, Fraction(1,2))
        self.assertIsNone(native_rain_week_event(self.run, members[:1], ("a","b")))
        self.assertIsNone(native_rain_week_event(self.run, members, ("a","c")))
        with self.assertRaises(ValueError):
            native_rain_week_event(self.run, [members[0], members[0]], ("a","b"))
        with self.assertRaises(ValueError):
            native_rain_week_event(self.run, members, ("a","a"))
        wrong = RunIdentity("OTHER", self.run.init, self.run.available_at, "PROXY",
                            self.run.cutoff, self.run.monday, self.run.coordinate)
        with self.assertRaises(ValueError):
            native_rain_week_event(self.run, [members[0], MemberRain("b",wrong,members[1].records)], ("a","b"))

    def test_strict_cutoff_equality_rejected_only_for_new_lane(self):
        equal = replace(self.run, available_at=self.run.cutoff)
        self.assertEqual(equal.available_at, equal.cutoff)  # legacy identity still valid
        with self.assertRaises(ValueError):
            ict_daily_native_accumulation(equal, self.path([1]*7))
        with self.assertRaises(ValueError):
            native_rain_week_event(equal, [], ("a","b"))
        with self.assertRaises(ValueError):
            replace(self.run, available_at=self.run.cutoff+timedelta(microseconds=1))
        pre = replace(self.run, available_at=self.run.cutoff-timedelta(microseconds=1))
        self.assertEqual(ict_daily_native_accumulation(pre, self.path([1]*7)), (Fraction(1),)*7)

    def test_sub_decimal_context_rain_increment_remains_strictly_wet(self):
        tiny=Decimal("1e-28")
        rows=[]
        for i in range(7):
            a=self.start+timedelta(days=i)
            rows += [AccumulatedRain(a,a+timedelta(hours=1),10 if i<3 else 0),
                     AccumulatedRain(a+timedelta(hours=1),a+timedelta(days=1),tiny if i<3 else 0)]
        with localcontext() as ctx:
            ctx.prec=2
            ctx.traps[Inexact]=True
            ctx.traps[Rounded]=True
            a=ict_daily_native_accumulation(self.run,tuple(rows))
            self.assertEqual(a[:3],(Fraction(10)+Fraction(tiny),)*3)
            self.assertTrue(all(x>10 for x in a[:3]))
            m=[MemberRain("a",self.run,tuple(rows)),MemberRain("b",self.run,self.path([10]*7))]
            self.assertEqual(native_rain_week_event(self.run,m,("a","b")).probability_fraction,Fraction(1,2))
            # Native same-epoch subtraction must also preserve a tiny nonzero increment.
            old=AccumulatedRain(self.start,self.start+timedelta(hours=1),10)
            end=AccumulatedRain(self.start,self.start+timedelta(days=1),Decimal("10.0000000000000000000000000001"))
            daily=ict_daily_native_accumulation(self.run,(old,end)+self.path([0]*7)[1:])
            self.assertEqual(daily[0],Fraction(10)+Fraction(tiny))

    def test_utc_and_bad_amounts(self):
        for a in (float("nan"), -1, True, float("inf")):
            with self.assertRaises(ValueError):
                AccumulatedRain(self.start, self.start + timedelta(hours=1), a)
        with self.assertRaises(ValueError):
            AccumulatedRain(self.start.replace(tzinfo=None), self.start+timedelta(hours=1), 1)

if __name__ == "__main__":
    unittest.main()
