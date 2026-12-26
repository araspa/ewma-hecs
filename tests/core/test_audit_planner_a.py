# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Rules the battery plan must keep, checked against sums worked out by hand."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    CHARGE,
    HOLD,
    SELF_USE,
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


# ------------------------------------------------------------------ planner-03


def cheapest_within(
    slots: list[Slot], energy: float, limit_kw: float
) -> tuple[float, tuple[str, ...]] | None:
    """The cheapest use or hold schedule that keeps the grid inside the limit.

    Tries every schedule. Counts what is left at the lowest price, as energy-model.md
    does. The battery is SPEC: 5 kW, 1 kWh kept back, no losses.
    """
    keep = min(s.buy for s in slots)
    best = None
    for modes in product((SELF_USE, HOLD), repeat=len(slots)):
        left, cost, ok = energy, 0.0, True
        for slot, mode in zip(slots, modes, strict=True):
            out = min(slot.load, 2.5, left - 1.0) if mode == SELF_USE else 0.0
            left -= out
            cost += (slot.load - out) * slot.buy
            ok &= (slot.load - out) / 0.5 <= limit_kw + 1e-9
        cost -= left * keep
        if ok and (best is None or cost < best[0]):
            best = cost, modes
    return best


@pytest.mark.parametrize(
    ("blocks", "soc"),
    [
        # Two heavy half hours at a low price, then a dear and quiet evening.
        (((2, 0, 7, 0.20), (6, 0, 1, 0.60)), 90),
        # The heavy half hour comes last, so some charge has to be kept for it.
        (((4, 0, 2, 0.60), (1, 0, 7, 0.20)), 40),
        # A price spike later is no reason to go over the limit now.
        (((2, 0, 7, 0.20), (4, 0, 2, 20.0)), 60),
    ],
)
def test_planner_03_the_battery_keeps_the_grid_inside_the_import_limit(
    blocks: tuple[tuple[int, float, float, float], ...], soc: float
) -> None:
    """While the battery can keep the house inside the import limit, the plan does."""
    slots = half_hours(*blocks)
    best = cheapest_within(slots, soc / 10, 5)
    assert best is not None  # it can be done
    plan = plan_battery(slots, soc, SPEC, Limits(import_kw=5, allow_grid_charge=False))
    assert max(s.grid_in / s.hours for s in plan.slots) <= 5 + 1e-6
    left = plan.slots[-1].soc / 10
    assert plan.cost - left * min(s.buy for s in slots) <= best[0] + 0.03


def test_planner_03_a_house_inside_the_limit_still_saves_the_battery() -> None:
    """Below the import limit the battery is kept for the dear hours, as before."""
    slots = half_hours((2, 0, 7, 0.20), (6, 0, 2, 0.60))
    plan = plan_battery(slots, 60, SPEC, Limits(import_kw=8, allow_grid_charge=False))
    assert [s.action for s in plan.slots[:2]] == [HOLD, HOLD]


def test_planner_03_the_storm_reserve_is_not_spent_on_the_import_limit() -> None:
    """Charge kept back for a storm stays, also when the house is over the limit."""
    slots = half_hours((8, 0, 7, 0.20))
    limits = Limits(import_kw=5, allow_grid_charge=False, storm_soc=80)
    plan = plan_battery(slots, 80, SPEC, limits)
    assert [s.soc for s in plan.slots] == [80.0] * 8


def test_planner_03_an_import_limit_that_cannot_be_kept_is_said() -> None:
    """When the house alone is over the import limit, the reason says so."""
    slots = half_hours((4, 0, 9, 0.30))
    plan = plan_battery(slots, 10, SPEC, Limits(import_kw=5))
    assert plan.slots[0].grid_in / 0.5 == pytest.approx(9.0)
    assert "9.0 kW" in plan.reason
    assert "limit of 5 kW" in plan.reason
    inside = plan_battery(slots, 10, SPEC, Limits(import_kw=10))
    assert "limit" not in inside.reason


# ------------------------------------------------------------------ planner-09


def test_planner_09_a_storm_reserve_out_of_reach_is_said() -> None:
    """When nothing can fill the battery to the storm reserve, the reason says so."""
    slots = half_hours((24, 0, 1, 0.30))
    limits = Limits(allow_grid_charge=False, storm_soc=90)
    plan = plan_battery(slots, 40, SPEC, limits)
    assert plan.action == HOLD
    assert max(s.soc for s in plan.slots) == 40
    assert "storm reserve" in plan.reason  # the words the storm watch looks for
    assert "90%" in plan.reason
    assert "out of reach" in plan.reason


def test_planner_09_a_battery_held_at_the_storm_reserve_says_why() -> None:
    """A battery that is held only for the storm names the storm reserve."""
    slots = half_hours((24, 0, 1, 0.30))
    plan = plan_battery(slots, 90, SPEC, Limits(storm_soc=90))
    assert plan.action == HOLD
    assert "storm reserve" in plan.reason
    assert "out of reach" not in plan.reason


def test_planner_09_other_reasons_to_hold_stay_as_they_were() -> None:
    """Without a storm the words about the price stay."""
    slots = half_hours((4, 0, 1, 0.10), (8, 0, 2, 0.60))
    plan = plan_battery(slots, 60, SPEC, SWITCHED_OFF)
    assert plan.action == HOLD
    assert plan.reason.startswith("Power is 0.100 per kWh now")
