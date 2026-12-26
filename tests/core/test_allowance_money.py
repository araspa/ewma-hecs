# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Past hours priced with a daily limit on a price period."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.hindsight import _energy_cost
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import CHARGE, Limits, Slot
from custom_components.hecs.core.replay import replay
from custom_components.hecs.core.savings import (
    bill,
    compare_plans,
    cost_gap,
    planned_rates,
    rows_since,
    what_if,
)
from custom_components.hecs.core.shadow import Shadow
from custom_components.hecs.core.tariff import Tariff, Window

FREE = Window("free", 0.0, 660, 840, limit=10.0)
PLAN = Tariff("free hours", 0.30, (FREE,))
DAY = datetime(2026, 7, 1, tzinfo=UTC)
SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)


def clock(ts):
    return datetime.fromtimestamp(ts, UTC)


def rows(days=1, free=8.0, **more):
    """A house that buys 1 kWh an hour, and `free` kWh in each free hour."""
    out = []
    for hour in range(24 * days):
        inside = 11 <= hour % 24 < 14
        bought = free if inside else 1.0
        if inside:
            used_before = free * (hour % 24 - 11)
            over = max(used_before + free - 10, 0) - max(used_before - 10, 0)
            cost = over * 0.30
        else:
            cost = 0.30
        out.append(
            HourRow(
                ts=int((DAY + timedelta(hours=hour)).timestamp()),
                load=bought,
                grid_in=bought,
                cost=cost,
                seconds=3600,
                **more,
            )
        )
    return out


# 21 hours at 1 kWh, and 24 kWh in the free period of which 10 are free.
TRUE = 0.30 * (21 + 14)


def test_compare_counts_each_plans_own_limit():
    other = Tariff("more free", 0.30, (replace(FREE, limit=20.0),))
    none = Tariff("all free", 0.30, (replace(FREE, limit=None),))
    costs = dict(compare_plans(rows(2), [PLAN, other, none], clock, PLAN))
    assert costs["free hours"] == pytest.approx(2 * TRUE)
    assert costs["more free"] == pytest.approx(2 * (TRUE - 3.0))
    assert costs["all free"] == pytest.approx(2 * 0.30 * 21)


def test_bill_prices_the_baselines_with_the_limit():
    made = bill(rows(2), PLAN, clock)
    assert made.actual == pytest.approx(2 * TRUE)
    assert made.no_battery == pytest.approx(2 * TRUE)
    assert made.no_solar == pytest.approx(2 * TRUE)


def test_bill_without_the_battery_fills_the_limit_again():
    day = rows(free=4.0)  # 12 kWh, of which the battery took 9
    for row in day[11:14]:
        row.batt_in, row.load = 3.0, 1.0
    made = bill(day, PLAN, clock)
    assert made.no_battery == pytest.approx(0.30 * 21)  # 3 kWh, all free


def test_cost_gap_knows_only_the_limit_was_cheap():
    day = rows()
    paid = sum(r.cost for r in day)
    bought = sum(r.grid_in for r in day)
    assert cost_gap(day, PLAN, clock) == pytest.approx(paid - 0.30 * (bought - 10))


def test_an_edited_price_keeps_what_was_paid():
    day = rows()
    for row in day:
        row.cost = row.grid_in * 0.50
    assert planned_rates(day[11], PLAN, clock)[2] is None
    assert bill(day, PLAN, clock).no_battery == pytest.approx(0.50 * 45)


def test_a_cut_hour_keeps_its_own_money():
    day = rows()
    start = day[12].ts + 1800
    first = rows_since(day, start, day[-1].ts + 3600, PLAN, clock)[0]
    assert first.cost == pytest.approx(day[12].cost / 2)


def test_what_if_stops_counting_free_power_at_the_limit():
    spec = BatterySpec(capacity=0, max_charge=0, max_discharge=0, round_trip=0.9)
    simple, smart = what_if(rows(2), PLAN, spec, Limits(), clock)
    assert simple == smart == pytest.approx(2 * TRUE)
    simple, smart = what_if(rows(2, free=1.0), PLAN, SPEC, Limits(), clock)
    free = replace(FREE, limit=None)
    unlimited = what_if(
        rows(2, free=1.0), replace(PLAN, windows=(free,)), SPEC, Limits(), clock
    )
    assert smart > unlimited[1]


def test_replay_prices_both_sides_with_the_limit():
    made = replay(rows(8), PLAN, clock, SPEC, Limits())
    assert made.actual == pytest.approx(8 * TRUE)
    assert made.planned < made.actual


def test_hindsight_counts_the_limit():
    slots = []
    for row in rows():
        buy, sell, tier = planned_rates(row, PLAN, clock)
        slots.append(replace(_slot(row, buy, sell), tier=tier))
    cost = _energy_cost(slots, [(r.grid_in, 0.0) for r in rows()])
    assert cost == pytest.approx(TRUE)


def _slot(row, buy, sell):
    return Slot(clock(row.ts), 1.0, row.pv, row.load, buy, sell)


def test_the_test_run_uses_its_own_limit():
    shadow = Shadow()
    for row in rows()[:13]:
        buy, sell, tier = planned_rates(row, PLAN, clock)
        shadow.last_ts, shadow.last_action = row.ts, CHARGE
        shadow.last_kw = 5.0
        for minute in range(5, 61, 5):
            shadow.decide(row.ts + minute * 60, CHARGE, 5.0)
        start = clock(row.ts)
        shadow.hour("2026-07-01", start, row, buy, sell, 0.0, SPEC, Limits(), tier)
    assert shadow.paid == pytest.approx(sum(r.cost for r in rows()[:13]))
    assert shadow.bought.kwh["2026-07-01|free"] > 10


def test_a_special_price_that_has_gone_is_kept():
    """An event is forgotten once it ends, and the hour still has its price."""
    day = rows()
    day[12].price_in, day[12].cost = 0.90, 0.90 * day[12].grid_in
    day[12].price_out = 0.0
    buy, _, tier = planned_rates(day[12], PLAN, clock)
    assert (buy, tier) == (pytest.approx(0.90), None)
    day[12].price_in = 0.30  # the price past the limit is no special price
    assert planned_rates(day[12], PLAN, clock)[2] is not None


def test_a_free_hour_that_has_gone_still_counts_as_offered():
    day = rows()
    paid = sum(r.cost for r in day)
    day[20].price_in, day[20].price_out, day[20].cost = 0.0, 0.0, 0.0
    assert cost_gap(day, PLAN, clock) == pytest.approx(paid - 0.30)
