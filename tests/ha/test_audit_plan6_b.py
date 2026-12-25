# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A plan that knows when selling stops, and the cost of a peak next month."""

from __future__ import annotations

from datetime import timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    Limits,
    Slot,
    plan_battery,
)

from .common import FLAT, House, at

# ------------------------------------- E1: a peak in the next month has its own days

# 0.50 for each kW and day: 15.00 per kW in June (30 days), 15.50 in July (31 days).
MIDNIGHT = {
    "demand_rate": 0.5,
    "demand_start": "00:00",
    "demand_end": "01:00",
    "demand_days": "all",
    "demand_keep_under": 0.0,
}


@pytest.mark.parametrize(
    ("evening", "bought"),
    [
        ("2026-06-30T22:30", 0.0),
        pytest.param("2026-06-29T22:30", 1.0, id="control-same-month"),
    ],
)
async def test_e1_a_peak_next_month_costs_the_days_of_that_month(
    house: House, evening: str, bought: float
) -> None:
    """A new high is paid for every day of the month it falls in, not of this month.

    From midnight to 01:00 the house needs 1 kWh. The grid adds 1 kW to the month's
    high. The battery saves that, for a wear of 15.25. In July the kW costs 15.50, so
    the battery is cheaper by 0.25. In June it costs 15.00, so the grid is.
    """
    when = at(evening)
    house.freezer.move_to(when)
    await house.start({"plan": {**FLAT, **MIDNIGHT}})
    foresight = house.hub.foresight
    first = when + timedelta(minutes=30)
    slots = [
        Slot(first, 1.0, 0.0, 0.0, 0.30, 0.0),
        Slot(first + timedelta(hours=1), 1.0, 0.0, 1.0, 0.30, 0.0),
    ]
    now = when.timestamp()
    limits = foresight.limits(Limits(wear=15.25, allow_grid_charge=False), now)
    spec = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
    plan = plan_battery(foresight.shape(slots, now, limits), 50, spec, limits)
    assert plan.slots[1].grid_in == pytest.approx(bought)
