# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A new monthly high is weighed once, however small, against every schedule there is."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import Limits, Slot, plan_battery

# The tiny cases: 4 kWh, 3 kW each way, 10% kept, 90% there and back, six half hours.
# All of the sums below are written out here and use nothing of the planner.
CAPACITY, POWER, RESERVE, ONE_WAY = 4.0, 3.0, 0.4, 0.9**0.5
SPEC = BatterySpec(capacity=4, max_charge=3, max_discharge=3, round_trip=0.9)
WAYS = ["use", "hold", 1 / 3, 2 / 3, 1.0]  # a number is a share of the charge power
SELL = 0.05

# Per half hour: None outside the window, or the month and the kW that are free in it.
Free = Sequence[tuple[int, float] | None]


def half_hour(level: float, use: float, way: Any, most: float) -> tuple[float, float]:
    """Energy held after half an hour, and energy bought. No sun in these cases."""
    if way == "use":
        given = min(use, POWER / 2, (level - RESERVE) * ONE_WAY)
        return level - given / ONE_WAY, use - given
    if way == "hold":
        return level, use
    into = min(way * POWER / 2, (CAPACITY - level) / ONE_WAY, most - use)
    into = max(into, 0.0)
    return level + into * ONE_WAY, use + into


def bill(
    prices: Sequence[float], grid: Sequence[float], level: float, kw: float, free: Free
) -> float:
    """Energy, and kw for each kW of a new high, once for each month.

    Charge that is left saves buying it later at the lowest price.
    """
    highs: dict[int, float] = {}
    for bought, window in zip(grid, free, strict=True):
        if window is not None:
            month, paid = window
            highs[month] = max(highs.get(month, 0.0), bought / 0.5 - paid)
    energy = sum(g * p for g, p in zip(grid, prices, strict=True))
    return energy + kw * sum(highs.values()) - min(prices) * ONE_WAY * level


def least_bill(
    prices: Sequence[float],
    uses: Sequence[float],
    level: float,
    most: float,
    kw: float,
    free: Free,
) -> float:
    """The lowest bill of every order of choices there is: up to 5 to the 6th."""
    ways = WAYS if most else WAYS[:2]

    def go(index: int, level: float, grid: list[float]) -> float:
        if index == len(prices):
            return bill(prices, grid, level, kw, free)
        ends = [half_hour(level, uses[index], way, (most or 9) / 2) for way in ways]
        return min(go(index + 1, after, [*grid, bought]) for after, bought in ends)

    return go(0, level, [])


def planned_bill(
    begin: datetime,
    prices: Sequence[float],
    uses: Sequence[float],
    soc: float,
    most: float,
    kw: float,
    free: Free,
    *,
    marked: bool = True,
) -> float:
    """The bill of the plan HECS makes, and a check of what the battery may do."""
    slots = [
        Slot(
            begin + timedelta(minutes=30 * i),
            0.5,
            0.0,
            use,
            price,
            SELL,
            peak_kw=window[1] if window is not None and marked else 0.0,
        )
        for i, (price, use, window) in enumerate(zip(prices, uses, free, strict=True))
    ]
    limits = Limits(allow_grid_charge=most > 0, import_kw=most or 9, peak_cost=kw)
    plan = plan_battery(slots, soc, SPEC, limits)
    assert all(s.soc >= 9.99 for s in plan.slots)
    assert all(s.grid_in <= (most or 9) / 2 + 1e-6 for s in plan.slots)
    assert all(s.grid_out == 0 for s in plan.slots)
    grid = [s.grid_in for s in plan.slots]
    return bill(prices, grid, CAPACITY * plan.slots[-1].soc / 100, kw, free)


# ------------------------------------------------------ lead-86: a small new high


# An aim of 0.5 kW and a use a little over it, at 0.54 and 0.52 kW. A new high of
# 0.04 kW costs 15 x 0.04 = 0.60 or 1.50 x 0.02 = 0.03, once and not in each half hour.
@pytest.mark.parametrize(
    ("prices", "use", "soc", "most", "kw"),
    [
        ([0.3, 0.45, 0.45, 0.2, 0.1, 0.3], 0.27, 30, 0, 15.0),
        ([0.6, 0.6, 0.45, 0.45, 0.45, 0.45], 0.26, 15, 2.5, 1.5),
        pytest.param([0.3] * 6, 0.5, 15, 9, 15.0, id="control-large-high"),
    ],
)
def test_lead_86_a_small_new_high_is_paid_for_once(
    prices: list[float], use: float, soc: float, most: float, kw: float
) -> None:
    """A new high of a few watts is weighed once, as a large one is."""
    begin = datetime(2026, 6, 1, 15, 0, tzinfo=UTC)
    uses = [use] * 6
    free: Free = [None, None, *[(6, 0.5)] * 4]
    after = planned_bill(begin, prices, uses, soc, most, kw, free)
    before = planned_bill(begin, prices, uses, soc, most, kw, free, marked=False)
    least = least_bill(prices, uses, CAPACITY * soc / 100, most, kw, free)
    assert least - 0.01 <= after <= before + 0.01


# ------------------------------------------------- lead-87: a window in the next month


# From 22:30 on 30 June: three half hours in June, three in July, all in the window.
# June has a high already; July has none, so only the owner's aim is free in it.
@pytest.mark.parametrize(
    ("prices", "uses", "soc", "most", "june", "july"),
    [
        ([0.3, 0.6, 0.2, 0.1, 0.45, 0.2], [1.4] * 6, 50, 9, 3.0, 1.0),
        (
            [0.6, 0.45, 0.3, 0.1, 0.1, 0.2],
            [0.25, 0.1, 0.75, 0.5, 0.75, 1.4],
            10,
            2.5,
            1.5,
            0.5,
        ),
        pytest.param(
            [0.3, 0.6, 0.2, 0.1, 0.45, 0.2],
            [1.4] * 6,
            50,
            9,
            1.0,
            1.0,
            id="control-same",
        ),
    ],
)
def test_lead_87_each_month_pays_for_its_own_high(
    prices: list[float],
    uses: list[float],
    soc: float,
    most: float,
    june: float,
    july: float,
) -> None:
    """A new high in July is paid for in July, and June keeps the high it has."""
    begin = datetime(2026, 6, 30, 22, 30, tzinfo=UTC)
    free: Free = [*[(6, june)] * 3, *[(7, july)] * 3]
    after = planned_bill(begin, prices, uses, soc, most, 6.0, free)
    least = least_bill(prices, uses, CAPACITY * soc / 100, most, 6.0, free)
    assert least - 0.01 <= after <= least + 0.05
