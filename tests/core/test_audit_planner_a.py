# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Rules the battery plan must keep, checked against sums worked out by hand."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    CHARGE,
    HOLD,
    Limits,
    Plan,
    Slot,
    plan_battery,
)

# No losses, so that every sum below can be done by hand. The lowest level is 10%,
# which is 1 kWh.
SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
START = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)
SWITCHED_OFF = Limits(allow_grid_charge=False)


def half_hours(*blocks: tuple[int, float, float, float]) -> list[Slot]:
    """Half hours from (how many, sun kW, house kW, price to buy)."""
    rows = [row[1:] for row in blocks for _ in range(row[0])]
    return [
        Slot(START + timedelta(minutes=30 * i), 0.5, pv / 2, house / 2, buy, 0.02)
        for i, (pv, house, buy) in enumerate(rows)
    ]


def with_goal(slots: list[Slot], index: int, level: float) -> list[Slot]:
    """A goal at the end of one half hour, which may buy although buying is off."""
    return [
        replace(
            s,
            may_charge=True if i <= index else s.may_charge,
            goal_soc=level if i == index else s.goal_soc,
        )
        for i, s in enumerate(slots)
    ]


def bought_for_battery(plan: Plan) -> float:
    """The kWh bought beyond what the house itself took from the grid."""
    return sum(
        max(s.grid_in - max(s.load - s.pv, 0.0), 0.0)
        for s in plan.slots
        if s.action == CHARGE
    )


# ------------------------------------------------------------------ planner-01


def test_planner_01_a_goal_buys_only_up_to_its_level() -> None:
    """With grid charging off, a goal of 30% buys up to 30% and not one bit more."""
    # 20% to 30% of 10 kWh is 1.0 kWh. The dear evening afterwards is no reason to buy.
    slots = with_goal(half_hours((12, 0, 0, 0.08), (8, 0, 2, 0.50)), 11, 30)
    plan = plan_battery(slots, 20, SPEC, SWITCHED_OFF)
    assert plan.slots[11].soc == pytest.approx(30, abs=0.1)
    assert bought_for_battery(plan) == pytest.approx(1.0, abs=0.01)
    assert max(s.soc for s in plan.slots) <= 30.1


def test_planner_01_a_goal_already_met_buys_nothing() -> None:
    """With grid charging off, a battery that is above its goal buys no power."""
    slots = with_goal(half_hours((12, 0, 0, 0.08), (8, 0, 2, 0.50)), 11, 30)
    plan = plan_battery(slots, 60, SPEC, SWITCHED_OFF)
    assert bought_for_battery(plan) == 0
    # Without a goal nothing is bought either.
    plain = [replace(s, may_charge=None, goal_soc=0.0) for s in slots]
    assert bought_for_battery(plan_battery(plain, 60, SPEC, SWITCHED_OFF)) == 0


def test_planner_01_a_goal_is_no_leave_to_buy_for_the_dear_evening() -> None:
    """With grid charging off, a goal for tomorrow buys nothing for tonight's peak."""
    # An empty battery at noon. The goal is 90% at the end of the cheap night, so the
    # night buys 8 kWh. Another 4 kWh at 0.25 to run the evening would be trading.
    day, peak, night = (4, 0, 0, 0.25), (4, 0, 2, 0.50), (8, 0, 0, 0.08)
    slots = with_goal(half_hours(day, peak, night), 15, 90)
    plan = plan_battery(slots, 10, SPEC, SWITCHED_OFF)
    assert plan.slots[15].soc == pytest.approx(90, abs=0.1)
    assert [i for i, s in enumerate(plan.slots) if s.action == CHARGE and i < 8] == []
    assert bought_for_battery(plan) == pytest.approx(8.0, abs=0.01)


@pytest.mark.parametrize(
    ("sun_kw", "wanted"),
    [
        (
            6.0,
            0.0,
        ),  # 1 kWh and 6 kWh of sun make 70%, so the goal is met without buying
        (3.0, 2.0),  # 1 kWh and 3 kWh of sun make 40%, so 2 kWh are missing
    ],
)
def test_planner_01_a_goal_leaves_room_for_the_sun(
    sun_kw: float, wanted: float
) -> None:
    """With grid charging off, a goal buys only what the sun leaves short."""
    night, sun, peak = (6, 0, 0, 0.08), (2, sun_kw, 0, 0.25), (8, 0, 2, 0.50)
    slots = with_goal(half_hours(night, sun, peak), 7, 60)
    plan = plan_battery(slots, 10, SPEC, SWITCHED_OFF)
    assert plan.slots[7].soc >= 59.9
    assert bought_for_battery(plan) == pytest.approx(wanted, abs=0.01)


def test_planner_01_a_goal_that_needs_power_still_buys_it_cheaply() -> None:
    """With grid charging off, a goal in the dear hours is still bought before them."""
    # From 10% to 50% is 4 kWh, and the cheap hours come first.
    slots = with_goal(half_hours((6, 0, 0, 0.08), (4, 0, 1, 0.50)), 9, 50)
    plan = plan_battery(slots, 10, SPEC, SWITCHED_OFF)
    assert plan.slots[9].soc == pytest.approx(50, abs=0.1)
    assert all(i < 6 for i, s in enumerate(plan.slots) if s.action == CHARGE)


def test_planner_01_an_inverter_that_cannot_hold_still_reaches_the_goal() -> None:
    """Without a way to hold the charge, the plan buys what the house takes out."""
    slots = with_goal(half_hours((10, 0, 2, 0.08), (6, 0, 2, 0.50)), 7, 50)
    limits = Limits(allow_grid_charge=False, allow_hold=False)
    plan = plan_battery(slots, 20, SPEC, limits)
    assert plan.slots[7].soc >= 49.9
    assert HOLD not in {s.action for s in plan.slots}


def test_planner_01_grid_charging_on_may_still_buy_past_the_goal() -> None:
    """With grid charging on, a goal is the least and never the most."""
    slots = with_goal(half_hours((12, 0, 0, 0.08), (8, 0, 2, 0.50)), 11, 30)
    plan = plan_battery(slots, 20, SPEC, Limits())
    assert max(s.soc for s in plan.slots) >= 89  # the evening takes 8 kWh
