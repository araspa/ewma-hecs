# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A peak in the next month, and selling that stops below zero, against every choice."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import Limits, Slot, plan_battery

# No losses, so that every sum below can be done by hand.
STEADY = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)

# ------------------------------------- E1: a peak in the next month has its own days


@pytest.mark.parametrize(
    ("day", "costs", "best"),
    [
        # 0.50 a day for each kW: 15.00 in June, 15.50 in July. The battery wears by
        # 15.25 for the 1 kWh of an hour, and what it gives is worth 0.30, as bought.
        # June buys: 0.30 + 15.00. July uses the battery: 0.30 + 15.25. Sum 30.85.
        ((6, 30), (15.0, 15.5), 30.85),
        # February has 28 days, so it buys: 0.30 + 14.00. March as July. Sum 29.85.
        ((2, 28), (14.0, 15.5), 29.85),
        # Control: both hours in July. One high of 15.50 against 2 x 15.25.
        pytest.param((7, 30), (15.5, 15.5), 16.10, id="control-one-month"),
    ],
)
def test_e1_each_month_pays_for_its_own_days(
    day: tuple[int, int], costs: tuple[float, float], best: float
) -> None:
    """A plan over the end of a month weighs each month by the days it has."""
    start = datetime(2026, *day, 23, tzinfo=UTC)
    begins = [start, start + timedelta(hours=1)]
    slots = [
        Slot(at, 1.0, 0.0, 1.0, 0.30, 0.0, peak_kw=1e-9, peak_cost=cost)
        for at, cost in zip(begins, costs, strict=True)
    ]
    # Limits has the month in which the plan starts, for a slot without its own cost.
    limits = Limits(wear=15.25, allow_grid_charge=False, peak_cost=costs[0])

    def bill(bought: list[float], wear: float) -> float:
        """What is paid, with each kWh that the battery gave worth 0.30."""
        highs: dict[int, float] = {}
        for at, kwh, cost in zip(begins, bought, costs, strict=True):
            highs[at.month] = max(highs.get(at.month, 0.0), kwh * cost)
        return 2 * 0.30 + wear + sum(highs.values())

    every = [
        bill([1.0 - used for used in uses], 15.25 * sum(uses))
        for uses in product((0.0, 1.0), repeat=2)
    ]
    assert min(every) == pytest.approx(best)
    plan = plan_battery(slots, 50, STEADY, limits)
    made = bill([s.grid_in for s in plan.slots], plan.wear_cost)
    assert made == pytest.approx(best)


# ------------------------ haeo-core-i1: a price below zero counts as 0 once HECS stops


def _paid(
    rows: list[tuple[float, float]], kept: tuple[float, ...], *, stopped: bool
) -> float:
    """What two hours cost when the battery ends each hour at these levels, in kWh.

    A battery of 10 kWh and 5 kW without losses that starts full and wears by 0.05
    for each kWh it gives. No house load. A kWh is bought at 0.30, and one that is
    left at the end is worth that. Selling below zero is stopped or paid for.
    """
    money, energy = 0.0, 10.0
    for (sun, sell), after in zip(rows, kept, strict=True):
        moved = after - energy  # above zero it charges
        if abs(moved) > 5:
            return float("inf")
        flow = sun - moved  # above zero it goes to the grid
        blocked = stopped and sell < 0
        if blocked and moved < 0:
            return float("inf")  # nothing can leave the house
        earned = 0.0 if blocked else max(flow, 0.0) * sell
        money += max(-flow, 0.0) * 0.30 - earned
        money += max(-moved, 0.0) * 0.05
        energy = after
    return money - 0.30 * energy


@pytest.mark.parametrize(
    ("early", "stopped", "best", "sold"),
    [
        # Sun of 5 kWh comes at -0.10 with a full battery. Selling 5 kWh first at 0.02
        # makes room: 5 x (0.05 - 0.02) = 0.15 lost. Without room the sun costs 0.50
        # while selling is paid for, and nothing once HECS stops it.
        pytest.param(0.02, True, 0.00, 0.0, id="stopped"),
        pytest.param(0.02, False, 0.15, 5.0, id="control-paid-for"),
        # At 0.20 the early sale earns by itself: 5 x (0.20 - 0.05) = 0.75.
        pytest.param(0.20, True, -0.75, 5.0, id="stopped-but-a-good-price-first"),
        pytest.param(0.20, False, -0.75, 5.0, id="control-a-good-price-first"),
    ],
)
def test_haeo_core_i1_the_plan_is_the_best_of_all(
    early: float, stopped: bool, best: float, sold: float
) -> None:
    """A price below zero counts as 0 while HECS stops the selling, else as it is."""
    rows = [(0.0, early), (5.0, -0.10)]
    start = datetime(2026, 7, 1, 11, tzinfo=UTC)
    slots = [
        Slot(start + timedelta(hours=i), 1.0, sun, 0.0, 0.30, sell)
        for i, (sun, sell) in enumerate(rows)
    ]
    if stopped:
        slots[1] = replace(slots[1], stopped=True)
    levels = [float(kwh) for kwh in range(11)]
    every = [_paid(rows, kept, stopped=stopped) for kept in product(levels, repeat=2)]
    # A full battery at the end is worth 10 x 0.30 = 3.00.
    assert min(every) + 3.00 == pytest.approx(best)

    plan = plan_battery(slots, 100, STEADY, Limits(allow_export=True, wear=0.05))
    kept = tuple(s.soc / 10 for s in plan.slots)
    assert _paid(rows, kept, stopped=stopped) + 3.00 == pytest.approx(best)
    assert plan.slots[0].grid_out == pytest.approx(sold)
    assert plan.slots[1].sell == -0.10  # the shown price stays


def test_haeo_core_i1_no_battery_sale_while_the_selling_is_stopped() -> None:
    """No battery sale is planned in an hour in which nothing can leave the house."""
    start = datetime(2026, 7, 1, 11, tzinfo=UTC)
    # Emptying the battery at -0.02 to fill it again at -0.30 would pay on paper.
    slots = [
        Slot(start, 1.0, 0.0, 0.0, 0.30, -0.02, stopped=True),
        Slot(start + timedelta(hours=1), 1.0, 0.0, 0.0, -0.30, -0.02, stopped=True),
    ]
    limits = Limits(allow_export=True)
    assert [s.grid_out for s in plan_battery(slots, 100, STEADY, limits).slots] == [
        0,
        0,
    ]
    # Control: when the selling works, 5 kWh go out for 0.10 and come back for -1.50.
    real = [replace(s, stopped=False) for s in slots]
    plan = plan_battery(real, 100, STEADY, limits)
    assert plan.slots[0].grid_out == pytest.approx(5)
    assert plan.cost == pytest.approx(0.10 - 1.50)
