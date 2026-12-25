# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The demand charge: an aim of 0 kW, a saved last month and the end of a month."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from custom_components.hecs.coordinator import HecsCoordinator
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import Limits, Plan, Slot, plan_battery
from custom_components.hecs.foresight import Foresight

from .common import FLAT, House, at
from .test_x2_demand import with_demand

# ------------------------------------------------------- gapplan-01: an aim of zero


# No sun, one price, 0.5 kWh above the reserve at 11:00 on the first of the month.
# The house uses 1.5 kW. A battery that is empty at 16:00 means buying 1.5 kW, and
# 1.5 x 0.50 x 30 days is 22.50. Five hours of 1.5 kW are 7.5 kWh, and the battery
# can hold 9 kWh above the reserve, so it can cover the whole window.
@pytest.mark.parametrize("aim", [0.0, pytest.param(0.1, id="control-small-aim")])
async def test_gapplan_01_an_aim_of_zero_fills_the_battery_before_the_window(
    house: House, aim: float
) -> None:
    """With an aim of 0 kW every kW bought in the window costs, from day one."""
    house.freezer.move_to(at("2026-06-01T11:00:10"))
    house.soc, house.load = 15.0, 1.5
    demand = {"demand_rate": 0.5, "demand_start": "16:00", "demand_end": "21:00"}
    await house.start(
        {
            "has_solar": False,
            "solar_power": [],
            "plan": {**FLAT, **demand, "demand_keep_under": aim},
        }
    )
    await house.tick(4)
    window = [
        s
        for s in house.hub.data.plan.slots
        if s.start.day == 1 and 16 <= s.start.hour < 21
    ]
    assert len(window) == 10
    assert max(s.load / s.hours for s in window) > 0.5  # the house does use power
    assert max(s.grid_in / s.hours for s in window) <= 0.11
    assert house.sent() == []  # Watch only: a plan, not one command


# The tiny cases: 4 kWh, 3 kW each way, 10% kept, 90% there and back. All of the
# sums below are written out here and use nothing of the planner.
CAPACITY, POWER, RESERVE, ONE_WAY = 4.0, 3.0, 0.4, 0.9**0.5
SPEC = BatterySpec(capacity=4, max_charge=3, max_discharge=3, round_trip=0.9)
WAYS = ["use", "hold", 1 / 3, 2 / 3, 1.0]  # a number is a share of the charge power


def half_hour(level: float, net: float, way: Any, most: float) -> tuple[float, float]:
    """Energy held after half an hour, and energy bought (or sold, below zero).

    net is the use less the sun, and most is the most the house may buy, in kWh.
    """
    room = min(POWER / 2, (CAPACITY - level) / ONE_WAY)
    into = min(max(-net, 0.0), room)  # spare sun goes in, whatever the mode
    if way == "use" and net > 0:
        given = min(net, POWER / 2, (level - RESERVE) * ONE_WAY)
        return level - given / ONE_WAY, net - given
    if way not in ("use", "hold"):
        into = max(into, min(way * POWER / 2, room, most - net))
    return level + into * ONE_WAY, net + into


def bill(
    slots: Sequence[Slot], grid: Sequence[float], level: float, kw: float
) -> float:
    """What it all costs: energy, and kw for each kW of the highest window half hour.

    Charge that is left saves buying it later at the lowest price.
    """
    energy = sum(
        g * (s.buy if g > 0 else s.sell) for s, g in zip(slots, grid, strict=True)
    )
    high = max(max(g, 0.0) / 0.5 for g in grid[2:])
    return energy + kw * high - min(s.buy for s in slots) * ONE_WAY * level


def plan_bill(slots: Sequence[Slot], plan: Plan, kw: float) -> float:
    """The same sum for a plan."""
    grid = [s.grid_in - s.grid_out for s in plan.slots]
    return bill(slots, grid, CAPACITY * plan.slots[-1].soc / 100, kw)


def least_bill(
    slots: Sequence[Slot], level: float, ways: Sequence[Any], most: float, kw: float
) -> float:
    """The lowest bill of every order of choices there is: 5 to the 6th of them."""

    def go(index: int, level: float, grid: list[float]) -> float:
        if index == len(slots):
            return bill(slots, grid, level, kw)
        net = slots[index].load - slots[index].pv
        ends = [half_hour(level, net, way, most) for way in ways]
        return min(go(index + 1, after, [*grid, bought]) for after, bought in ends)

    return go(0, level, [])


# Each case is prices, sun and use per half hour from 15:00 to 18:00 (the window
# starts at 16:00), the level at 15:00, the most the house may buy in kW, the demand
# price per kW per day, and whether the battery can lower the highest half hour.
# "may-not-buy" has grid charging switched off.
@pytest.mark.parametrize(
    ("prices", "pv", "load", "soc", "most", "rate", "saves"),
    [
        pytest.param([0.3] * 6, 0.0, 0.5, 15, 9, 0.5, True, id="one-price"),
        pytest.param([0.3] * 2 + [0.2] * 4, 0.0, 0.5, 15, 9, 0.5, True, id="cheaper"),
        pytest.param([0.2] * 2 + [0.4] * 4, 0.0, 0.5, 15, 9, 0.5, False, id="dearer"),
        pytest.param([0.3] * 6, 0.3, 0.6, 20, 9, 0.5, True, id="some-sun"),
        pytest.param([0.3] * 6, 0.9, 0.4, 40, 9, 0.5, False, id="much-sun"),
        pytest.param([0.3] * 6, 0.0, 0.5, 15, 0, 0.5, False, id="may-not-buy"),
        pytest.param([0.3] * 6, 0.0, 0.5, 15, 2.5, 0.5, True, id="small-breaker"),
        pytest.param([0.3] * 6, 0.0, 1.4, 15, 9, 0.5, False, id="too-small-battery"),
        pytest.param([0.6] * 2 + [0.1] * 4, 0, 0.5, 15, 9, 0.001, False, id="low-fee"),
        pytest.param([0.3] * 6, 0.0, 0.02, 10, 9, 0.5, False, id="hardly-any-use"),
    ],
)
def test_gapplan_01_an_aim_of_zero_in_these_tiny_cases(
    prices: list[float],
    pv: float,
    load: float,
    soc: float,
    most: float,
    rate: float,
    saves: bool,
) -> None:
    """In these tiny cases an aim of 0 kW saves money when it can and never adds cost."""
    plan = {"demand_rate": rate, "demand_keep_under": 0}
    hub = SimpleNamespace(
        options={"plan": plan},
        inverter=SimpleNamespace(preset=None),
        is_holiday=lambda _: False,
    )
    foresight = Foresight(cast("HecsCoordinator", hub))
    begin = at("2026-06-01T15:00")
    slots = [
        Slot(begin + timedelta(minutes=30 * i), 0.5, pv, load, price, 0.05)
        for i, price in enumerate(prices)
    ]
    now = begin.timestamp()
    limits = Limits(allow_grid_charge=most > 0, import_kw=most or 9)
    limits = foresight.limits(limits, now)
    kw = rate * 30  # June
    made = plan_battery(foresight.shape(slots, now, limits), soc, SPEC, limits)
    after = plan_bill(slots, made, kw)
    # Slots without a mark are planned as if there were no demand charge.
    before = plan_bill(slots, plan_battery(slots, soc, SPEC, limits), kw)
    ways = WAYS if most else WAYS[:2]
    least = least_bill(slots, CAPACITY * soc / 100, ways, (most or 9) / 2, kw)
    assert least - 0.01 <= after <= before + 0.01
    if saves:
        assert after < before - 1
        assert after == pytest.approx(least, abs=0.6)
    assert all(s.soc >= 9.99 for s in made.slots)
    assert all(s.grid_in <= (most or 9) / 2 + 1e-6 for s in made.slots)


# ------------------------------------------------- lead-47: last month, saved as zero


# Version 2.1.10 saved 0 kW for a month without one measured half hour.
@pytest.mark.parametrize(
    ("kw", "cost", "shown"),
    [(0.0, 0.0, None), pytest.param(3.0, 46.5, 3.0, id="control-above-zero")],
)
async def test_lead_47_a_zero_for_last_month_from_an_older_version(
    house: House, kw: float, cost: float, shown: float | None
) -> None:
    """A last month saved as 0 by an older version may mean nothing was measured."""
    house.freezer.move_to(at("2026-06-10T09:00"))
    await house.start(with_demand())
    foresight = house.hub.foresight
    foresight.load(
        {
            "demand": {"peak": 0.0, "month": "2026-06"},
            "last_month": {"month": "2026-05", "kw": kw, "cost": cost},
        }
    )
    await house.tick()
    assert house.attributes("sensor", "demand_peak")["last_month_kw"] == shown


async def test_lead_47_a_measured_zero_is_kept_over_two_restarts(house: House) -> None:
    """Control: a month that was measured and bought nothing stays 0."""
    house.freezer.move_to(at("2026-06-30T09:59"))
    house.battery, house.load = 0.0, 0.0
    await house.start(with_demand())
    await house.minutes(33)
    await house.jump(at("2026-07-01T09:00"))
    foresight = house.hub.foresight
    for _ in range(2):
        kept = json.loads(json.dumps(foresight.dump()))
        foresight.last_month = None
        foresight.load(kept)
    last = foresight.last_month
    assert last is not None
    assert last["month"] == "2026-06"
    assert last["kw"] == 0
    assert last["cost"] == 0


# ------------------------------------------------ lead-87: the first of the next month


# The highest half hour so far is 6 kW and the aim is 2 kW. The next day belongs to
# a new month on 30 June, and to the same month on 29 June.
@pytest.mark.parametrize(
    ("day", "next_limit"), [("30", 2.0), pytest.param("29", 6.0, id="control-29th")]
)
async def test_lead_87_a_new_month_starts_without_a_peak(
    house: House, day: str, next_limit: float
) -> None:
    """A window in the next month is planned from the owner's aim, not this peak."""
    house.freezer.move_to(at(f"2026-06-{day}T08:00"))
    await house.start(with_demand())
    house.hub.foresight.load({"demand": {"peak": 6.0, "month": "2026-06"}})
    house.hub.replan()
    await house.tick()
    today = at(f"2026-06-{day}T08:00").date()
    limits: dict[int, set[float]] = {}
    for slot in house.hub.slots:
        if 10 <= slot.start.hour < 14:
            limits.setdefault((slot.start.date() - today).days, set()).add(slot.peak_kw)
    assert limits[0] == {6.0}
    assert limits[1] == {next_limit}
    assert house.sent() == []
