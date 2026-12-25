# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A peak in the next month, and selling that stops below zero, against every choice."""

from __future__ import annotations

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
