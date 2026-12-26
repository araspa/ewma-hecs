# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A daily limit on a free or cheap price period."""

import itertools
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core import planner
from custom_components.hecs.core.allowance import (
    Tier,
    Used,
    bill_import,
    day_bounds,
    dump_drawn,
    load_drawn,
    use_today,
)
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.planner import (
    Job,
    Limits,
    Slot,
    bill_plan,
    plan_battery,
    schedule,
)
from custom_components.hecs.core.tariff import Tariff, Window

SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
NONE = BatterySpec(capacity=0, max_charge=0, max_discharge=0, round_trip=0.9)
DAY = datetime(2026, 7, 1, tzinfo=UTC)
FREE = Window("free", 0.0, 660, 840, limit=24.0)


def tariff(*windows, base=0.30):
    return Tariff("test", base, windows or (FREE,))


def clock(zone):
    return lambda ts: datetime.fromtimestamp(ts, zone)


def total(slots, grid):
    used, money = Used(), 0.0
    for slot, kwh in zip(slots, grid, strict=True):
        money += kwh * slot.buy + used.charge(slot.tier, kwh)
    return money


def day(rates, start=DAY, load=0.5, pv=0.0, sell=0.0):
    out = []
    for i in range(48):
        when = start + timedelta(minutes=30 * i)
        end = when + timedelta(minutes=30)
        out.append(
            Slot(
                when,
                0.5,
                pv,
                load,
                rates.import_over(when, end),
                sell,
                tier=rates.tier(when, end),
            )
        )
    return out


# --- the price periods -------------------------------------------------------


def test_off_by_default_and_never_for_live_prices():
    plain = tariff(Window("free", 0.0, 660, 840))
    assert not plain.limited
    assert plain.tier(DAY.replace(hour=11), DAY.replace(hour=12)) is None
    assert not replace(tariff(), live=True).limited


def test_tier_of_a_stretch():
    tier = tariff().tier(
        DAY.replace(hour=13, minute=30), DAY.replace(hour=14, minute=30)
    )
    assert tier == Tier("2026-07-01|free", 0.5, 0.30, 24.0, 24.0)
    own = tariff(replace(FREE, after=0.10))
    assert own.tier(DAY.replace(hour=12), DAY.replace(hour=13)).extra == 0.10
    assert tariff().tier(DAY.replace(hour=15), DAY.replace(hour=16)) is None


def test_price_now_and_next_change_once_used():
    rates = tariff()
    noon = DAY.replace(hour=12)
    spent = {"2026-07-01|free"}
    assert rates.price_now(noon) == 0.0
    assert rates.price_now(noon, spent) == 0.30
    assert rates.price_now(noon + timedelta(days=1), spent) == 0.0
    assert rates.next_change(noon) == DAY.replace(hour=14)
    # Spent today, the next change is tomorrow's free period.
    assert rates.next_change(noon, spent=spent) == noon.replace(day=2, hour=11)


def test_past_midnight_counts_on_the_day_bought():
    night = tariff(Window("night", 0.0, 1320, 120, limit=5.0))
    late = night.tier(DAY.replace(hour=23), DAY.replace(hour=23, minute=30))
    early = night.tier(DAY.replace(hour=1), DAY.replace(hour=1, minute=30))
    assert late.key == early.key == "2026-07-01|night"
    after = DAY + timedelta(days=1, hours=1)
    assert night.tier(after, after + timedelta(minutes=30)).key == "2026-07-02|night"


# --- use so far today --------------------------------------------------------


def row(hour, grid_in, seconds=3600.0):
    ts = int(hour.timestamp())
    return ts, HourRow(ts=ts, grid_in=grid_in, seconds=seconds)


def test_use_from_rows_and_records():
    rates = tariff()
    rows = dict([row(DAY.replace(hour=11), 8.0), row(DAY.replace(hour=12), 6.0)])
    now = DAY.replace(hour=13).timestamp()
    use = use_today(rates, rows, {}, now, clock(UTC))["2026-07-01|free"]
    assert (use.used, use.left, use.complete) == (14.0, 10.0, True)
    drawn = {int(DAY.replace(hour=11).timestamp()): {"2026-07-01|free": [2.0, 3600]}}
    use = use_today(rates, rows, drawn, now, clock(UTC))["2026-07-01|free"]
    assert use.used == 8.0


def test_time_nobody_measured_takes_its_share():
    rates = tariff()
    rows = dict([row(DAY.replace(hour=12), 6.0)])  # 11:00 to 12:00 is a gap
    now = DAY.replace(hour=13).timestamp()
    use = use_today(rates, rows, {}, now, clock(UTC))["2026-07-01|free"]
    assert not use.complete
    assert use.used == 6.0  # the least that was bought
    assert use.planned == pytest.approx(6.0 + 24 / 3)
    assert use.left == pytest.approx(10.0)
    # Nothing measured at all never leaves the whole limit.
    assert use_today(rates, {}, {}, now, clock(UTC))["2026-07-01|free"].left == (
        pytest.approx(8.0)
    )


def test_use_starts_again_at_local_midnight():
    zone = timezone(timedelta(hours=5, minutes=45))  # not a whole hour from UTC
    night = tariff(Window("night", 0.0, 1320, 360, limit=10.0))
    midnight = datetime(2026, 7, 2, tzinfo=zone).astimezone(UTC)
    hour = midnight.replace(minute=0)  # begins 15 minutes before local midnight
    rows = dict([row(hour, 4.0)])
    now = (hour + timedelta(hours=1)).timestamp()
    use = use_today(night, rows, {}, now, clock(zone))["2026-07-02|night"]
    assert use.used == pytest.approx(3.0)  # the three quarters after midnight


@pytest.mark.parametrize(("date", "hours"), [("2026-10-04", 5), ("2026-04-05", 7)])
def test_dst_days_count_the_real_length(date, hours):
    zone = ZoneInfo("Australia/Sydney")
    night = tariff(Window("night", 0.0, 0, 360, limit=12.0))
    start, _ = day_bounds(datetime.fromisoformat(date).replace(tzinfo=zone))
    now = start.astimezone(UTC) + timedelta(hours=hours)
    use = use_today(night, {}, {}, now.timestamp(), clock(zone))[f"{date}|night"]
    assert use.total_s == hours * 3600
    assert use.left == 0.0  # the whole period passed unmeasured


# --- the ledger --------------------------------------------------------------


def snap(when, power, price):
    return Snapshot(
        ts=when.timestamp(),
        pv=0.0,
        load=0.0,
        ev=0.0,
        flex=0.0,
        grid_in=power,
        grid_out=0.0,
        batt_in=0.0,
        batt_out=0.0,
        price_in=price,
        price_out=0.0,
    )


def test_ledger_charges_the_after_price_past_the_limit():
    rates = tariff(replace(FREE, limit=1.0))
    book = Ledger()
    book.bill_import = lambda hour, a, b, kwh: bill_import(
        rates, book, hour, a, b, kwh, clock(UTC)
    )
    at = DAY.replace(hour=11)
    for minute in range(31):
        book.add(snap(at + timedelta(minutes=minute), 6.0, 0.0))
    made = book.rows[int(at.timestamp())]
    assert made.grid_in == pytest.approx(3.0)
    assert made.cost == pytest.approx(2.0 * 0.30)
    kept = load_drawn(dump_drawn(book.drawn), [int(at.timestamp())])
    assert kept[int(at.timestamp())]["2026-07-01|free"] == [
        pytest.approx(3.0),
        1800.0,
    ]


@pytest.mark.parametrize(
    "bad",
    [None, [], {"x": 1}, {"0": []}, {"0": {"k": [1]}}, {"0": {"k": [-1, 5]}},
     {"0": {"k": [float("nan"), 5]}}, {"0": {"k": [True, 5]}}, {"0": {"k": [1, 9999]}}],
)  # fmt: skip
def test_damaged_records_are_dropped(bad):
    assert load_drawn(bad, [0]) == {}


# --- the plan ----------------------------------------------------------------


def test_no_limit_takes_the_old_path(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("limit code ran without a limit")

    monkeypatch.setattr(planner, "_plan_limited", boom)
    plain = day(tariff(Window("free", 0.0, 660, 840)))
    assert all(s.tier is None for s in plain)
    plan_battery(plain, 30, SPEC, Limits())


def test_plan_never_counts_more_cheap_energy_than_the_limit():
    rates = tariff(replace(FREE, limit=4.0))
    slots = day(rates, load=1.0)
    limits = Limits()
    made = plan_battery(slots, 10, SPEC, limits)
    true = total(slots, [s.grid_in for s in made.slots])
    money = sum(s.grid_in * s.buy for s in made.slots)
    assert money == pytest.approx(true)
    inside = sum(
        s.grid_in for s, slot in zip(made.slots, slots, strict=True) if slot.tier
    )
    cheap = sum(
        s.grid_in * (0.30 - s.buy) / 0.30
        for s, slot in zip(made.slots, slots, strict=True)
        if slot.tier
    )
    assert cheap <= 4.0 + 1e-6
    assert inside >= 4.0 - 1e-6  # and it does use the free kWh
    ignored = bill_plan(
        plan_battery([replace(s, tier=None) for s in slots], 10, SPEC, limits), slots
    )
    assert made.cost <= ignored.cost + 1e-9


def true_value(made, slots, keep):
    true = total(slots, [s.grid_in for s in made.slots])
    wear = 0.0
    return true + wear - keep * SPEC.capacity * made.slots[-1].soc / 100


def test_plan_against_brute_force_and_ignoring_the_limit():
    rng = random.Random(4)
    worst = 0.0
    for _ in range(30):
        limit = rng.choice([0.5, 1.5, 3.0, 6.0])
        rate = rng.choice([0.0, 0.05])
        after = rng.choice([None, 0.45])
        slots = []
        for i in range(4):
            cheap = 1 <= i <= 2
            buy = rate if cheap else rng.choice([0.25, 0.5])
            extra = (0.30 if after is None else after) - rate
            slots.append(
                Slot(
                    DAY + timedelta(hours=i),
                    1.0,
                    0.0,
                    rng.choice([0.5, 1.0, 2.0]),
                    buy,
                    0.0,
                    tier=Tier("d|free", 1.0, extra, limit, limit) if cheap else None,
                )
            )
        keep = max(min(s.buy for s in slots) * SPEC.one_way, 0)
        soc = 20.0
        made = plan_battery(slots, soc, SPEC, Limits(allow_export=False))
        got = true_value(made, slots, keep)
        best = None
        # Brute force over self use, hold and charging in tenths of full power.
        for path in itertools.product(range(-2, 11), repeat=4):
            energy, grid = SPEC.capacity * soc / 100, []
            for slot, act in zip(slots, path, strict=True):
                if act == -2:
                    energy, grid_in, *_ = planner.step(
                        slot, 0.0, energy, "self_use", 0.0, SPEC, Limits()
                    )
                elif act == -1:
                    grid_in = max(slot.load - slot.pv, 0)
                else:
                    stored = min(
                        act / 10 * SPEC.max_charge,
                        (SPEC.capacity - energy) / SPEC.one_way,
                    )
                    energy += stored * SPEC.one_way
                    grid_in = slot.load + stored
                grid.append(grid_in)
            value = total(slots, grid) - keep * energy
            best = value if best is None else min(best, value)
        ignored = bill_plan(
            plan_battery(
                [replace(s, tier=None) for s in slots],
                soc,
                SPEC,
                Limits(allow_export=False),
            ),
            slots,
        )
        assert got <= true_value(ignored, slots, keep) + 1e-9
        worst = max(worst, got - best)
    # The plan works in steps of battery level, so a small gap is expected.
    assert worst <= 0.2, worst


def test_a_car_is_not_booked_as_free_past_the_limit():
    slots = day(tariff(), load=0.0)
    spare = [0.0] * 48
    car = Job("car", 11.0, 40.0)
    (booking,), _ = schedule([car], slots, spare, 63.0, [0.0] * 48)
    assert booking.cost == pytest.approx(16 * 0.30)
    free = tariff(Window("free", 0.0, 660, 840))
    (booking,), _ = schedule([car], day(free, load=0.0), spare, 63.0, [0.0] * 48)
    assert booking.cost == pytest.approx(7 * 0.30)  # 33 kWh fit in three hours


def test_the_house_takes_its_part_of_the_limit_first():
    slots = day(tariff(replace(FREE, limit=10.0)), load=1.0)
    grid = [1.0] * 48  # the house takes 6 kWh in the free period
    (booking,), _ = schedule([Job("car", 7.0, 10.0)], slots, [0.0] * 48, 63.0, grid)
    assert booking.cost == pytest.approx(6 * 0.30)
