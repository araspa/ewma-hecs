# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Savings and plan costs, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.savings import (
    bill,
    compare_plans,
    cost_gap,
    retimed_costs,
)
from custom_components.hecs.core.tariff import Tariff, Window

START = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp())


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def bought(hour: int, price: float, kwh: float = 1.0) -> HourRow:
    """An hour in which the house bought all it used at one price."""
    return HourRow(
        ts=START + hour * 3600,
        load=kwh,
        grid_in=kwh,
        cost=kwh * price,
        seconds=3600,
    )


# money-01: 15 days of 1 kW bought at 0.25 cost 360 x 0.25 = 90.00 and save nothing.
@pytest.mark.parametrize("price_now", [0.25, 0.35, 0.20])
def test_money_01_a_new_price_is_no_saving(price_now: float) -> None:
    """Editing the price of a flat plan saves nothing and misses nothing."""
    rows = [bought(h, 0.25) for h in range(15 * 24)]
    plan = Tariff("Flat", price_now)
    result = bill(rows, plan, clock)
    assert result.actual == pytest.approx(90.0)
    assert result.saved_total == pytest.approx(0.0)
    assert result.saved_battery == pytest.approx(0.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(0.0)


# Each day: 18 hours buy 1 kWh at 0.25. 6 sunny hours use 1 kWh and sell 2 at 0.05.
# Without solar the 6 sunny hours cost 6 x 0.25 = 1.50, and nothing is sold for
# 12 x 0.05 = 0.60. Solar saved 2.10 a day, so 21.00 in ten days.
@pytest.mark.parametrize("prices_now", [(0.25, 0.05), (0.35, 0.08), (0.20, 0.0)])
def test_money_01_solar_hours_keep_the_price_of_their_day(
    prices_now: tuple[float, float],
) -> None:
    """An hour that bought nothing is worth the price in force, not the new one."""
    rows = []
    for hour in range(10 * 24):
        if 9 <= hour % 24 < 15:
            rows.append(
                HourRow(
                    ts=START + hour * 3600,
                    pv=3.0,
                    load=1.0,
                    grid_out=2.0,
                    credit=0.10,
                    seconds=3600,
                )
            )
        else:
            rows.append(bought(hour, 0.25))
    plan = Tariff("Flat", prices_now[0], export_rate=prices_now[1])
    result = bill(rows, plan, clock)
    assert result.saved_total == pytest.approx(21.0)
    assert result.saved_battery == pytest.approx(0.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(0.0)


# Each day: 18 hours buy 1 kWh at 0.20, three peak hours buy 1 kWh at 0.50 and the
# battery carries the other three. It saved 3 x 0.50 = 1.50 a day, 15.00 in ten days.
# Paid 3.60 + 1.50 = 5.10 for 21 kWh, against 21 x 0.20 = 4.20: 0.90 a day missed.
@pytest.mark.parametrize("prices_now", [(0.20, 0.50), (0.22, 0.60), (0.15, 0.40)])
def test_money_01_each_price_period_keeps_its_own_old_price(
    prices_now: tuple[float, float],
) -> None:
    """The peak and the rest of the day are each priced as they were."""
    rows = []
    for hour in range(10 * 24):
        clock_hour = hour % 24
        if 18 <= clock_hour < 21:
            rows.append(
                HourRow(
                    ts=START + hour * 3600, load=1.0, batt_out=1.0, seconds=3600, soc=50
                )
            )
        else:
            rows.append(bought(hour, 0.50 if 15 <= clock_hour < 18 else 0.20))
    plan = Tariff("Peaky", prices_now[0], [Window("Peak", prices_now[1], 900, 1260)])
    result = bill(rows, plan, clock)
    assert result.saved_total == pytest.approx(15.0)
    assert result.saved_battery == pytest.approx(15.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(9.0)


def test_money_01_holds_for_hours_measured_and_saved_by_the_ledger() -> None:
    """The same rule for hours that were read minute by minute and stored."""
    ledger = Ledger()
    for minute in range(12 * 60 + 1):
        sunny = 4 * 60 <= minute < 6 * 60
        ledger.add(
            Snapshot(
                ts=START + minute * 60,
                pv=0.4 if sunny else 0.0,
                load=0.4,
                grid_in=0.0 if sunny else 0.4,
                grid_out=0.0,
                price_in=0.25,
            )
        )
    stored = Ledger()
    stored.load(ledger.dump())
    rows = stored.between(START, START + 12 * 3600)
    # Two sunny hours of 0.4 kWh that would have cost 0.25 each kWh: 0.20.
    # The ramps at the edges of the sunny spell are worth well under a cent.
    result = bill(rows, Tariff("Flat", 0.35), clock)
    assert result.saved_total == pytest.approx(0.20, abs=0.003)


def test_money_01_a_free_hour_does_not_make_other_hours_free() -> None:
    """The price of a special hour is its own and says nothing of its neighbours."""
    free = bought(10, 0.0)
    free.price_in = free.price_out = 0.0
    own_sun = HourRow(ts=START + 11 * 3600, pv=1.0, load=1.0, seconds=3600)
    rows = [bought(8, 0.25), free, own_sun]
    # Only the hour on own sun saved anything: 1 kWh x 0.25.
    assert bill(rows, Tariff("Flat", 0.35), clock).saved_total == pytest.approx(0.25)


def test_money_01_a_price_step_inside_the_hour_is_not_a_new_price() -> None:
    """Heavy use in one half of a split hour is no sign that the plan was edited."""
    plan = Tariff("Peaky", 0.20, [Window("Peak", 0.50, 900, 1230)])
    split = bought(20, 0.0, 2.0)
    split.cost = 1.8 * 0.50 + 0.2 * 0.20
    # Without sun and battery the same 1.8 x 0.50 + 0.2 x 0.20 = 0.94 is paid.
    assert bill([split], plan, clock).saved_total == pytest.approx(0.0)
    # An edited plan would give the next hour of this price what was paid, 0.47.
    own_sun = HourRow(ts=split.ts + 86400, pv=1.0, load=1.0, seconds=3600)
    # 1 kWh at the average of the hour, 0.35.
    assert bill([split, own_sun], plan, clock).saved_total == pytest.approx(0.35)


# money-13: 30 days carry 30 supply charges, wherever in the day they begin.
@pytest.mark.parametrize("first_hour", [0, 12, 23])
def test_money_13_thirty_days_carry_thirty_supply_charges(first_hour: int) -> None:
    """720 hours in a row are 30 days, also when they touch 31 dates."""
    rows = [bought(first_hour + h, 0.0, 0.0) for h in range(720)]
    plan = Tariff("Supply only", 0.0, supply_per_day=1.0)
    assert compare_plans(rows, [plan], clock) == [("Supply only", pytest.approx(30.0))]
    best = retimed_costs(rows, [plan], BatterySpec(0, 0, 0), Limits(), clock)
    assert best == {"Supply only": pytest.approx(30.0)}


def test_money_13_days_without_hours_are_not_charged() -> None:
    """Two whole days a week apart carry two supply charges."""
    rows = [bought(day * 24 + h, 0.0, 0.0) for day in (0, 7) for h in range(24)]
    plan = Tariff("Supply only", 0.0, supply_per_day=1.0)
    assert compare_plans(rows, [plan], clock) == [("Supply only", pytest.approx(2.0))]


# money-16: 30 days of 1 kW at 0.20 and 1.00 a day. Days 11 to 15 were not measured:
# 25 x 24 x 0.20 = 120.00 of measured energy, 30 supply charges, 120 hours unknown.
def test_money_16_unmeasured_days_are_counted_and_keep_their_supply_charge() -> None:
    """A gap is told as a gap, and the supply charge of those days is still due."""
    rows = [bought(h, 0.20) for h in range(30 * 24) if not 10 <= h // 24 < 15]
    result = bill(rows, Tariff("Flat", 0.20, supply_per_day=1.0), clock)
    assert result.supply == pytest.approx(30.0)
    assert result.actual == pytest.approx(150.0)
    assert result.days == 25
    assert result.missing_hours == pytest.approx(120.0)


def test_money_16_a_whole_period_has_nothing_missing() -> None:
    """The hour still running is not a gap."""
    rows = [bought(h, 0.20) for h in range(49)]
    rows[-1].seconds = 600
    result = bill(rows, Tariff("Flat", 0.20, supply_per_day=1.0), clock)
    assert result.supply == pytest.approx(3.0)
    assert result.missing_hours == 0.0
    rows[5].seconds = 1800
    assert bill(rows, Tariff("Flat", 0.20), clock).missing_hours == pytest.approx(0.5)


# money-17: 2 kWh sold at 0.05 in one half hour and 2 kWh bought at 0.30 in the other.
def test_money_17_a_battery_that_did_nothing_saved_nothing() -> None:
    """Selling and buying in one hour is no loss of a battery that stood still."""
    row = HourRow(
        ts=START,
        pv=2.5,
        load=2.5,
        grid_in=2.0,
        grid_out=2.0,
        cost=0.60,
        credit=0.10,
        seconds=3600,
    )
    plan = Tariff("Flat", 0.30, export_rate=0.05)
    result = bill([row], plan, clock)
    assert result.saved_battery == pytest.approx(0.0)
    # Without solar: 2.5 x 0.30 = 0.75. Paid 0.50.
    assert result.saved_total == pytest.approx(0.25)
    # 10 Wh from the battery is worth at most 10 Wh at 0.30.
    row.batt_out, row.load = 0.01, 2.51
    assert bill([row], plan, clock).saved_battery == pytest.approx(0.0, abs=0.0031)


@pytest.mark.parametrize(
    ("flows", "saved"),
    [
        # The battery ran the house: 2 kWh not bought at 0.30.
        ({"load": 2.0, "batt_out": 2.0}, 0.60),
        # It took 2 kWh of sun that would have sold for 0.05.
        ({"pv": 3.0, "load": 1.0, "batt_in": 2.0}, -0.10),
        # It bought 3 kWh for later on top of the 1 kWh the house used.
        ({"load": 1.0, "grid_in": 4.0, "batt_in": 3.0, "cost": 1.20}, -0.90),
        # It ran the house and sold 3 kWh: 2 x 0.30 + 3 x 0.05.
        ({"load": 2.0, "batt_out": 5.0, "grid_out": 3.0, "credit": 0.15}, 0.75),
    ],
)
def test_money_17_a_battery_that_worked_is_paid_for_its_work(
    flows: dict[str, float], saved: float
) -> None:
    """Every kWh through the battery is worth what it replaced."""
    row = HourRow(ts=START, seconds=3600, **flows)
    plan = Tariff("Flat", 0.30, export_rate=0.05)
    assert bill([row], plan, clock).saved_battery == pytest.approx(saved)
