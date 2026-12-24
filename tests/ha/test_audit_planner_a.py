# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the inverter is told when a goal meets a switched-off grid charge."""

from __future__ import annotations

import pytest

from .common import CHARGING, FRONIUS, MODE, House, at


async def night_with_a_goal(house: House, soc: float) -> None:
    """From 01:00 in the cheap night: a goal of 30% by 05:00, grid charging off."""
    await house.add_inverter()
    house.soc = soc
    house.load = 0.0
    await house.start({**FRONIUS})
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))
    await house.call(
        "hecs.charge_battery", target=30, by=at("2026-06-10T05:00").isoformat()
    )
    await house.control()
    await house.minutes(225)


async def test_planner_01_a_goal_stops_buying_at_its_level(house: House) -> None:
    """The battery is charged to the goal the owner set and not to the top."""
    await night_with_a_goal(house, 20)
    orders = [
        data["option"] for name, data in house.sent() if data["entity_id"] == MODE
    ]
    assert CHARGING in orders  # the goal does need power
    assert house.soc == pytest.approx(30, abs=1)


async def test_planner_01_a_goal_already_met_sends_no_charge_order(
    house: House,
) -> None:
    """A battery above its goal is never told to charge while the switch is off."""
    await night_with_a_goal(house, 60)
    orders = [
        data["option"] for name, data in house.sent() if data["entity_id"] == MODE
    ]
    assert orders.count(CHARGING) == 0
    assert house.soc <= 60
