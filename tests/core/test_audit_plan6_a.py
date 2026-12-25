# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A goal for a battery that slows down, storm words and minutes nobody read."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    HOLD,
    SELF_USE,
    Limits,
    Plan,
    Slot,
    plan_battery,
)

START = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)
# No losses, so that every sum below can be done by hand.
STEADY = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
# 5 kW up to 80%, then 0.5 kW, as learned for each 5% of charge.
SLOWS = replace(STEADY, taper=(5.0,) * 16 + (0.5,) * 4)
NO_GRID = Limits(allow_grid_charge=False)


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
            may_charge=True if i <= index else None,
            goal_soc=level if i == index else 0.0,
        )
        for i, s in enumerate(slots)
    ]


def bought(plan: Plan) -> float:
    """The kWh bought in slots where the house itself needs nothing."""
    return sum(s.grid_in for s in plan.slots if s.load == 0)


# -------------------------------------------------- lead-155: a goal and a taper


# Two hours of 5 kW sun come before the goal. Worked backwards from the goal, the
# battery takes 0.25 kWh in each half hour above 80% and 2.5 kWh in each below.
@pytest.mark.parametrize(
    ("spec", "goal", "kwh"),
    [
        # 100% less 4 x 0.25 kWh is 90%, and from 20% to 90% is 7 kWh.
        (SLOWS, 100, 7.0),
        # 85% to 80% is an hour. The hour before that is 5 kWh, so 30% is needed first.
        (SLOWS, 85, 1.0),
        # Controls: the sun fills a battery that never slows, or a lower goal, alone.
        pytest.param(STEADY, 100, 0.0, id="control-no-taper"),
        pytest.param(SLOWS, 80, 0.0, id="control-low-goal"),
    ],
)
def test_lead_155_a_goal_is_reached_with_a_battery_that_slows_down(
    spec: BatterySpec, goal: float, kwh: float
) -> None:
    """The night buys what the sun cannot put into a battery that slows, and no more."""
    slots = half_hours((8, 0, 0, 0.08), (4, 5, 0, 0.25), (4, 0, 2, 0.50))
    plan = plan_battery(with_goal(slots, 11, goal), 20, spec, NO_GRID)
    assert plan.slots[11].soc >= goal - 0.1
    assert bought(plan) == pytest.approx(kwh, abs=0.02)


def nearest_to_goal(slots: list[Slot], energy: float, goal: float) -> float:
    """The kWh short of the goal that no schedule can do better than.

    Tries every way to use, hold or charge at a third, two thirds or full speed. The
    battery is SLOWS: 5 kW up to 8 kWh, 0.5 kW above, 1 kWh kept back, no losses.
    """
    best = goal
    for modes in product((SELF_USE, HOLD, 1 / 3, 2 / 3, 1.0), repeat=len(slots)):
        level = energy
        for slot, mode in zip(slots, modes, strict=True):
            fast = min(0.5, max(8 - level, 0.0) / 5)
            room = min(5 * fast + 0.5 * (0.5 - fast), 10 - level)
            net = slot.pv - slot.load
            if isinstance(mode, float):
                level += max(room * mode, min(max(net, 0.0), room))
            elif net > 0:
                level += min(net, room)
            elif mode == SELF_USE:
                level -= min(-net, 2.5, max(level - 1.0, 0.0))
        best = min(best, max(goal - level, 0.0))
    return best


@pytest.mark.parametrize(
    ("blocks", "soc", "goal"),
    [
        (((3, 0, 0, 0.08), (3, 5, 0, 0.25)), 20, 100),
        (((2, 0, 1, 0.08), (4, 3, 1, 0.25)), 40, 95),
        (((3, 0, 1, 0.08), (3, 6, 1, 0.08)), 30, 90),
        (((2, 0, 0, 0.08), (2, 0, 2, 0.10), (2, 4, 0, 0.25)), 10, 85),
        (((3, 0, 0, 0.08), (3, 0.4, 0, 0.25)), 70, 100),
    ],
)
def test_lead_155_no_schedule_gets_closer_to_the_goal(
    blocks: tuple[tuple[int, float, float, float], ...], soc: float, goal: float
) -> None:
    """With grid charging off, a goal is reached as well as any schedule can.

    The night is cheap in every case, so no kWh towards the goal costs too much to buy.
    """
    slots = half_hours(*blocks)
    short = nearest_to_goal(slots, soc / 10, goal / 10)
    plan = plan_battery(with_goal(slots, 5, goal), soc, SLOWS, NO_GRID)
    assert goal / 10 - plan.slots[5].soc / 10 <= short + 0.02
