# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fixed-power devices need instantaneous room for an entire on cycle."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    Job,
    Limits,
    Slot,
    plan_battery,
    schedule,
    schedule_ranked,
)

START = datetime(2026, 6, 1, tzinfo=UTC)
PUMP = Job("pump", 2, 2, fixed=True, min_on_s=900)
SLOT = Slot(START, 1, 0, 0, 0.30, 0.05)


def test_partial_wattage_is_never_a_booking_for_a_switch():
    (pump,), total = schedule([PUMP], [SLOT], [0], 4, [3.5])
    assert pump.slots == {}
    assert pump.short == 2
    assert total == [0]
    (flexible,), _ = schedule([Job("car", 2, 2)], [SLOT], [0], 4, [3.5])
    assert flexible.slots == {0: 0.5}


def test_minimum_run_does_not_cross_a_capacity_gap():
    slots = [
        replace(SLOT, start=START + timedelta(minutes=30 * i), hours=0.5, buy=price)
        for i, price in enumerate([0.02, 0.03, 0.12, 0.1])
    ]
    job = replace(PUMP, min_on_s=2700)
    (pump,), _ = schedule([job], slots, [0] * 4, 2, [0, 0.1, 0, 0])
    assert pump.slots == {2: 1, 3: 1}
    assert pump.cost == pytest.approx(0.22)
    assert pump.short == 0
    (pump,), _ = schedule([job], slots[:3], [0] * 3, 2, [0, 0.1, 0])
    assert pump.short == 2


def test_missing_interval_is_never_an_unbroken_cycle():
    slots = [SLOT, replace(SLOT, start=START + timedelta(hours=2))]
    job = replace(PUMP, kwh=3, min_on_s=5400)
    (pump,), _ = schedule([job], slots, [0, 0], 2)
    assert pump.slots == {}


def test_do_not_start_in_a_slot_that_only_has_room_after_a_deadline():
    car = Job("car", 2, 1, latest=START + timedelta(minutes=30))
    (_, pump), total = schedule([car, PUMP], [SLOT], [0], 2)
    assert total == [1]
    assert pump.slots == {}


def test_short_run_prorates_sun_and_keeps_instantaneous_capacity():
    pump = replace(PUMP, kwh=0.5)
    (first, second), total = schedule(
        [pump, replace(PUMP, key="water")], [SLOT], [1], 2
    )
    assert first.slots == {0: 0.5}
    assert first.cost == pytest.approx(0.25 * (0.30 + 0.05))
    assert second.slots == {}
    assert total == [0.5]


@pytest.mark.parametrize("ranked", [False, True])
def test_nearly_full_car_can_still_start_at_full_speed(ranked):
    car = Job("car", 3, 0.5)
    if ranked:
        base = plan_battery([SLOT], 10, BatterySpec(10, 5, 5), Limits(import_kw=4))
        (first, pump), _ = schedule_ranked([car], [PUMP], [SLOT], base, 4)
    else:
        (first, pump), _ = schedule([car, PUMP], [SLOT], [0], 4)
    assert first.slots == {0: 0.5}
    assert pump.slots == {}
    # A higher-priority pump can instead start, leaving the car 2 kW.
    (pump, second), _ = schedule([PUMP, car], [SLOT], [0], 4)
    assert pump.slots == {0: 2}
    assert second.slots == {0: 0.5}


@pytest.mark.parametrize("replan", [True, False])
def test_short_run_before_battery_keeps_capacity_across_priority_groups(replan):
    limits = Limits(import_kw=2)

    def plan(flex):
        return plan_battery([SLOT], 10, BatterySpec(10, 5, 5), limits, flex=flex)

    (first, second), total = schedule_ranked(
        [replace(PUMP, kwh=0.5)],
        [replace(PUMP, key="water")],
        [SLOT],
        plan([0]),
        2,
        plan if replan else None,
    )
    assert first.slots == {0: 0.5}
    assert second.slots == {}
    assert total == [0.5]


def test_minimum_on_time_must_fit_before_the_deadline():
    job = replace(PUMP, latest=START + timedelta(minutes=10))
    (pump,), _ = schedule([job], [SLOT], [0], 2)
    assert pump.slots == {}
    job = replace(job, latest=START + timedelta(minutes=15))
    (pump,), _ = schedule([job], [SLOT], [0], 2)
    assert pump.slots == {0: 0.5}
    assert pump.short == 1.5
