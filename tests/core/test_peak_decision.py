# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The first peak-protection decision must be executable before weather is known."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    CHARGE,
    HURDLE,
    LEVELS,
    SELF_USE,
    SLOT_COST,
    Limits,
    Slot,
    _first_cost,
    _forecast_with_margin,
    plan_battery,
    step,
    three_days,
)

SPEC = BatterySpec(10, 5, 5)
LIMITS = Limits(import_kw=8, export_kw=1.5)
START = datetime(2026, 1, 1, 14, tzinfo=UTC)
CASES = three_days(0.35, 0.2)


def block():
    return [
        Slot(START, 0.5, 2.65, 0.5, 0.09, 0),
        Slot(START + timedelta(minutes=30), 0.5, 0, 0.5, 0.09, 0, economic_goal_soc=55),
        Slot(START + timedelta(hours=1), 0.5, 0, 2, 0.55, 0),
        Slot(START + timedelta(minutes=90), 0.5, 0, 1.7, 0.55, 0),
    ]


def test_peak_goal_accounts_for_clouds_before_the_last_cheap_slot():
    slots = block()
    protected = plan_battery(slots, 20, SPEC, LIMITS, scenarios=CASES)
    # Equivalent conventional goal, with the original central first interval.
    owner = list(slots)
    owner[1] = replace(slots[1], goal_soc=55, economic_goal_soc=0)
    ordinary = plan_battery(owner, 20, SPEC, LIMITS, scenarios=CASES)
    assert ordinary.action == SELF_USE
    assert protected.action == CHARGE
    assert protected.charge_kw == 5
    assert protected.slots[0].grid_in == pytest.approx(0.35)
    # A cloudy, busy interval really occurs. Even giving both plans maximum
    # recovery in the final cheap interval, delaying makes the peak dearer.
    _, sun, use = CASES[0]
    costs = []
    closing = []
    for plan in (ordinary, protected):
        energy = 2.0
        cost = 0.0
        for i, slot in enumerate(slots):
            actual = replace(slot, pv=slot.pv * sun, load=slot.load * use)
            if i == 0:
                action, fraction = plan.action, plan.charge_kw / SPEC.max_charge
            else:
                action, fraction = (CHARGE, 1.0) if i == 1 else (SELF_USE, 0.0)
            energy, bought, *_ = step(actual, 0, energy, action, fraction, SPEC, LIMITS)
            cost += bought * slot.buy
            assert bought <= LIMITS.import_kw * slot.hours
        costs.append(cost)
        closing.append(energy)
    assert costs[1] < costs[0]
    assert closing[1] >= closing[0]


def test_solar_that_fills_the_charge_limit_is_never_a_buy_request():
    slots = block()
    slots[0] = replace(slots[0], pv=3.0)
    plan = plan_battery(slots, 20, SPEC, LIMITS, scenarios=CASES, previous=CHARGE)
    assert plan.action == SELF_USE
    assert plan.charge_kw == 0


def test_no_extra_grid_when_forecast_sun_can_meet_goal():
    slots = block()
    slots[1] = replace(slots[1], pv=3)
    owner = [
        replace(s, goal_soc=s.economic_goal_soc, economic_goal_soc=0) for s in slots
    ]
    plain = plan_battery(owner, 20, SPEC, LIMITS, scenarios=CASES)
    assert plan_battery(slots, 20, SPEC, LIMITS, scenarios=CASES) == plain
    assert plain.action == SELF_USE


@pytest.mark.parametrize("site_ban", [True, False])
def test_economic_goal_cannot_unlock_charging(site_ban):
    slots = block()
    limits = replace(LIMITS, allow_grid_charge=not site_ban)
    if not site_ban:
        slots[0] = replace(slots[0], may_charge=False)
    plan = plan_battery(slots, 20, SPEC, limits, scenarios=CASES)
    assert plan.action != CHARGE


def test_owner_goal_has_priority_and_unchanged_first_action():
    slots = block()
    slots[1] = replace(slots[1], goal_soc=35)
    plain = [replace(s, economic_goal_soc=0) for s in slots]
    assert plan_battery(slots, 20, SPEC, LIMITS, scenarios=CASES) == plan_battery(
        plain, 20, SPEC, LIMITS, scenarios=CASES
    )


def test_no_scenarios_keeps_ordinary_goal_scoring():
    slots = block()
    plain = [
        replace(s, goal_soc=s.economic_goal_soc, economic_goal_soc=0) for s in slots
    ]
    assert plan_battery(slots, 20, SPEC, LIMITS) == plan_battery(
        plain, 20, SPEC, LIMITS
    )


def test_continuation_uses_the_actual_clipped_rounded_power_request():
    # A nominal cap restricts the 5 kW option to 1.663 kWh over half an hour.
    # The order remains 3.33 kW when a scenario has more headroom.
    first = replace(block()[0], pv=0.0, load=0.0)
    continuation = [0.0] * (LEVELS + 1)
    score = _first_cost(
        [(1.0, first, continuation)], (CHARGE, 1.0), 2.0, 1.663, 0.0, SPEC, LIMITS, 0.0
    )
    expected = 3.33 * first.hours * (first.buy + HURDLE) + SLOT_COST
    assert score == pytest.approx(expected)


@pytest.mark.parametrize("scenarios", [(), [(1, 1, 1)], three_days(0.1, 0.1)])
@pytest.mark.parametrize("target", [0, 35])
def test_margin_survives_a_peak_starting_at_maximum_discharge(scenarios, target):
    plans = []
    for busy in (1, 2):
        slots = [
            Slot(
                START + timedelta(minutes=i * 30),
                0.5,
                0,
                2.5 if i == busy else 0,
                0.55 if i else 0.09,
                0,
                economic_goal_soc=target if i == 0 else 0,
            )
            for i in range(4)
        ]
        plan = plan_battery(
            slots, 40, SPEC, LIMITS, margin_kwh=1.4, scenarios=scenarios
        )
        assert plan.action == CHARGE
        assert plan.charge_kw <= SPEC.max_charge
        assert sum(s.load for s in plan.slots) == 2.5
        assert plan.cost == pytest.approx(sum(s.grid_in * s.buy for s in plan.slots))
        plans.append(plan)
    assert plans[0].charge_kw == plans[1].charge_kw


def test_only_physically_deliverable_margin_in_the_first_peak():
    first = Slot(START, 0.5, 0, 0, 0.1, 0)
    slots = [
        replace(first, start=START + timedelta(minutes=i * 30), buy=price)
        for i, price in enumerate([0.1, 0.6, 0.6, 0.6, 0.1, 0.6])
    ]
    flex = [0, 2.5, 2, 1.5, 0, 0]
    guarded = _forecast_with_margin(slots, flex, SPEC, 1, 1, 8)
    assert [s.load for s in guarded] == [0, 0, 0.5, 1, 0, 0]
    guarded = _forecast_with_margin(slots, flex, SPEC, 1, 1, 0.75)
    assert [s.load for s in guarded] == [0, 0, 0.25, 0.5, 0, 0]
    assert all(s.load == 0 for s in slots)


def test_last_interval_prices_exact_gap_and_separates_solar_from_request():
    slots = [
        Slot(START, 0.5, 1.1, 0.2, 0.09, 0, economic_goal_soc=45),
        Slot(START + timedelta(minutes=30), 0.5, 0, 0, 0.5, 0),
    ]
    covered = plan_battery(slots, 40, SPEC, LIMITS, scenarios=[(1, 1, 1)])
    assert covered.action == SELF_USE
    result = plan_battery(slots, 40, SPEC, LIMITS, scenarios=CASES)
    assert result.action == CHARGE
    assert result.charge_kw == 1.06
    assert result.target_soc == 45
    assert result.slots[0].charge_kw == pytest.approx(1.8)
    assert result.slots[0].grid_in == 0
    assert result.reason.startswith("If solar falls short")
    slots[0] = replace(slots[0], pv=0)
    cloudy = plan_battery(slots, 40, SPEC, LIMITS, scenarios=CASES)
    assert cloudy.charge_kw == 1.06
    assert cloudy.slots[0].grid_in == pytest.approx(0.73)
    assert cloudy.charge_kw < SPEC.max_charge / 3


@pytest.mark.parametrize("ban", ["owner", "interval", "site"])
def test_last_interval_cannot_buy_without_permission(ban):
    slots = [
        Slot(START, 0.5, 1.1, 0.2, 0.09, 0, economic_goal_soc=45),
        Slot(START + timedelta(minutes=30), 0.5, 0, 0, 0.5, 0),
    ]
    limits = replace(LIMITS, allow_grid_charge=ban != "site")
    if ban == "interval":
        slots[0] = replace(slots[0], may_charge=False)
    if ban == "owner":
        slots[0] = replace(slots[0], goal_soc=40)
    result = plan_battery(slots, 40, SPEC, limits, scenarios=CASES)
    assert result.action == SELF_USE
    assert result.charge_kw == 0
