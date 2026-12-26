# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A goal for a battery that slows down, storm words and minutes nobody read."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.demand import DemandSpec, DemandTracker
from custom_components.hecs.core.planner import (
    CHARGE,
    HOLD,
    SELF_USE,
    Limits,
    Plan,
    Slot,
    plan_battery,
)
from custom_components.hecs.core.storm import storm_in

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


# ------------------------------------------------ lead-156: the storm reserve


def test_lead_156_charging_that_cannot_reach_the_reserve_says_so() -> None:
    """A plan that buys all it can but stays below the storm reserve promises nothing."""
    # 0.2 kW is left under the import limit: 2.4 kWh in twelve hours, so 64%.
    slots = half_hours((24, 0, 1, 0.30))
    plan = plan_battery(slots, 40, STEADY, Limits(import_kw=1.2, storm_soc=90))
    assert plan.action == CHARGE
    assert max(s.soc for s in plan.slots) <= 64.1
    assert "Filling to at least" not in plan.reason
    assert "storm reserve of 90% is out of reach" in plan.reason
    assert "may not charge" not in plan.reason  # it is charging from the grid


def test_lead_156_charging_that_reaches_the_reserve_keeps_its_words() -> None:
    """Control: a plan that does reach the storm reserve says that it fills to it."""
    slots = half_hours((24, 0, 1, 0.30))
    plan = plan_battery(slots, 40, STEADY, Limits(storm_soc=90))
    assert plan.action == CHARGE
    assert plan.reason == "Filling to at least 90% for the storm reserve"


@pytest.mark.parametrize(
    ("sun_kw", "level", "missed"),
    [
        (1.2, 44, True),  # 0.2 kW is spare for two hours, so 44% at the most
        pytest.param(4.0, 100, False, id="control-enough-sun"),
    ],
)
def test_lead_156_a_little_sun_does_not_hide_the_warning(
    sun_kw: float, level: float, missed: bool
) -> None:
    """A plan that waits for the sun says when that is too little for the reserve."""
    slots = half_hours((4, sun_kw, 1, 0.30), (20, 0, 1, 0.30))
    limits = Limits(allow_grid_charge=False, storm_soc=90)
    plan = plan_battery(slots, 40, STEADY, limits)
    assert plan.action == SELF_USE
    assert max(s.soc for s in plan.slots) == pytest.approx(level, abs=0.1)
    assert plan.reason.startswith("The plan expects solar to supply the house")
    assert ("storm reserve of 90% is out of reach" in plan.reason) is missed


def test_lead_156_no_storm_is_named_without_a_storm() -> None:
    """An empty battery on hold is not kept for a storm that nobody asked about."""
    slots = half_hours((4, 0, 1, 0.10), (8, 0, 2, 0.60))
    empty = replace(STEADY, min_soc=0)
    limits = Limits(allow_grid_charge=False, reserve_soc=0)
    plan = plan_battery(slots, 0, empty, limits, previous=HOLD)
    assert plan.action == HOLD
    assert "storm" not in plan.reason


# ------------------------------------------- lead-157: the end of another warning

STORM = "Severe Thunderstorm Warning for the city."


@pytest.mark.parametrize(
    "other",
    [
        "The flood watch for the rivers and creeks has been cancelled.",
        "The flood watch has been cancelled for the rivers and creeks.",
        "The flood watch has been cancelled and river levels are falling.",
        "The bushfire Watch and Act for the hills has been cancelled.",
        "Flood and surf warnings have been cancelled.",
        "The flood watch and the fire weather warning have expired.",
        "The flood watch for this area has been cancelled.",
        "The flood watch for all rivers has been cancelled.",
        pytest.param(
            "The flood watch for the rivers has been cancelled.", id="control"
        ),
    ],
)
def test_lead_157_the_end_of_another_warning_leaves_the_storm(other: str) -> None:
    """The word "and" in a sentence about a flood does not end a live storm warning."""
    assert storm_in([f"{STORM} {other}"]) == f"{STORM} {other}"
    assert storm_in([f"{other} {STORM}"]) == f"{other} {STORM}"


@pytest.mark.parametrize(
    "end",
    [
        "This and the flood watch have been cancelled.",
        "The flood watch and this warning have expired.",
        "The flood watch for the rivers and creeks and this warning have expired.",
        "The flood watch and the warning for the city have been cancelled.",
        "The flood watch and all other warnings have been cancelled.",
        "Flood and thunderstorm warnings are cancelled.",
        "The flood watch and the wind warning have been cancelled.",
        "Storm and flood warnings are cancelled.",
        "The watch and the flood warning have been cancelled.",
        "The flood watch is cancelled and the storm has passed.",
        "The flood watch has expired and it is all clear.",
    ],
)
def test_lead_157_the_end_of_both_warnings_still_ends_the_storm(end: str) -> None:
    """Control: a sentence that ends this warning too still ends the storm."""
    assert storm_in([f"{STORM} {end}"]) is None


# ------------------------------------------------ lead-158: minutes nobody read


def demand_after(*minutes: tuple[int, float | None]) -> DemandTracker:
    """A demand window at 16:00, read every 30 seconds: (how many minutes, kW)."""
    tracker = DemandTracker(DemandSpec(rate=0.35, start=16 * 60, end=21 * 60))
    now = datetime(2026, 6, 10, 16, 0, tzinfo=UTC)
    for count, kw in minutes:
        for _ in range(2 * count):
            tracker.update(now.timestamp(), now, kw)
            now += timedelta(seconds=30)
    return tracker


@pytest.mark.parametrize("unread", [1, 5, 9])
def test_lead_158_an_unread_meter_does_not_lower_the_heading(unread: int) -> None:
    """Twenty minutes at 6 kW and then no reading is heading for 6 kW, not for 4."""
    tracker = demand_after((20, 6.0), (unread, None))
    assert tracker.projected == pytest.approx(6.0)


def test_lead_158_a_meter_that_reads_nothing_bought_does_lower_it() -> None:
    """Control: twenty minutes at 6 kW and then a real 0 kW is heading for 4 kW."""
    tracker = demand_after((20, 6.0), (1, 0.0))
    # 6 kW for 20 minutes is 2 kWh, over half an hour that is 4 kW.
    assert tracker.projected == pytest.approx(4.0)


def test_lead_158_minutes_nobody_read_are_not_free_in_the_half_hour_so_far() -> None:
    """The half hour so far leaves out the minutes that were never read."""
    # 6 kW until 16:10, unread until 16:20, then 6 kW until the last look at 16:29:30.
    # That is 1170 seconds at 6 kW, or 1.95 kWh. The 10 unread minutes are left out, so
    # it is spread over the other 20 minutes of the half hour: 5.85 kW.
    tracker = demand_after((10, 6.0), (10, None), (10, 6.0))
    assert tracker.block == pytest.approx(5.85)
    # Control: without a gap, 1770 of the 1800 seconds at 6 kW are 5.9 kW.
    assert demand_after((30, 6.0)).block == pytest.approx(5.9)
