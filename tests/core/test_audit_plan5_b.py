# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A hold ends when there is spare sun that the battery needs."""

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
    Slot,
    plan_battery,
)

START = datetime(2026, 7, 1, 10, 0, tzinfo=UTC)
EFF = 0.9**0.5  # lost once on the way in and once on the way out
SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
LIMITS = Limits(allow_grid_charge=False)
DAYS = ((0.3, 0.7, 1.1), (0.4, 1.0, 1.0), (0.3, 1.2, 0.9))

Hour = tuple[float, float, float]  # sun, house and price of one half hour


def slots(hours: list[Hour]) -> list[Slot]:
    return [
        Slot(START + timedelta(minutes=30 * i), 0.5, pv, load, buy, 0.05)
        for i, (pv, load, buy) in enumerate(hours)
    ]


# Each half hour has 2.0 - 0.4 = 1.6 kWh of spare sun. During a hold the Sungrow package
# sells it for 1.6 x 0.05 = 0.08. Stored, it replaces power at 0.45 later: 1.6 x 0.9 x
# 0.45 = 0.648. At 70% the four sunny half hours could fill the battery twice, so only the
# poor day makes the first one matter.
@pytest.mark.parametrize(
    ("soc", "days"), [(15, ()), (40, ()), (15, DAYS), (40, DAYS), (70, DAYS)]
)
@pytest.mark.parametrize("previous", [HOLD, SELF_USE, None])
def test_judge_01_a_hold_ends_when_the_sun_can_fill_the_battery(
    previous: str | None, soc: float, days: tuple[tuple[float, float, float], ...]
) -> None:
    """With spare sun to store the plan asks for normal use, also after a hold."""
    day = [(2.0, 0.4, 0.28)] * 4 + [(0.0, 1.5, 0.45)] * 8
    plan = plan_battery(
        slots(day), soc, SPEC, LIMITS, previous=previous, scenarios=days
    )
    assert plan.action == SELF_USE


# Spare sun of 0.5 - 0.4 = 0.1 kWh sells for 0.1 x 0.05 = 0.005. Stored, it replaces power at
# 0.28 later: 0.1 x 0.9 x 0.28 = 0.0252. The battery should hold 35% after four half hours.
@pytest.mark.parametrize("previous", [HOLD, SELF_USE, None])
def test_judge_01_a_hold_ends_also_when_a_level_is_wanted(previous: str | None) -> None:
    """A little spare sun ends a hold too, also when a poor day may miss the level."""
    day = [(0.5, 0.4, 0.20), (0.0, 0.2, 0.28), (0.3, 0.4, 0.20), (1.0, 0.2, 0.20)]
    hours = slots([*day, (0.5, 0.8, 0.28)])
    hours[3] = replace(hours[3], economic_goal_soc=35)
    days = ((0.6, 0.5, 1.2), (0.3, 1.0, 1.0), (0.1, 1.4, 0.9))
    plan = plan_battery(hours, 10, SPEC, Limits(), previous=previous, scenarios=days)
    assert plan.action == SELF_USE


def test_judge_01_a_hold_without_spare_sun_goes_on() -> None:
    """Control: a hold in cheap hours still lasts until the price goes up."""
    day = [(0.3, 0.4, 0.10)] * 2 + [(0.0, 1.5, 0.45)] * 8
    plan = plan_battery(slots(day), 40, SPEC, LIMITS, previous=HOLD)
    assert plan.action == HOLD


def used(energy: float, hour: Hour, hold: bool, idle: bool) -> tuple[float, float]:
    """Energy after a half hour and its cost. idle: no charging during a hold."""
    pv, load, buy = hour
    spare = pv - load
    if spare > 0:
        stored = 0.0 if hold and idle else min(spare, 2.5, (10 - energy) / EFF)
        return energy + stored * EFF, -(spare - stored) * 0.05
    given = 0.0 if hold else min(-spare, 2.5, (energy - 1) * EFF)
    return energy - given / EFF, (-spare - given) * buy


@pytest.mark.parametrize("idle", [True, False], ids=["idle-in-hold", "charges-in-hold"])
@pytest.mark.parametrize(
    "day",
    [
        [(0.0, 0.4, 0.10)] * 2 + [(2.0, 0.4, 0.28)] * 2 + [(0.0, 1.5, 0.45)] * 2,
        [(0.0, 0.4, 0.10)] * 3 + [(1.0, 0.4, 0.20)] * 3 + [(0.0, 1.0, 0.45)] * 2,
        [(0.0, 0.4, 0.10)] + [(1.0, 0.4, 0.10)] * 2 + [(0.0, 1.5, 0.45)] * 3,
    ],
)
def test_judge_01_a_plan_followed_step_by_step_costs_the_least(
    day: list[Hour], idle: bool
) -> None:
    """Followed one half hour at a time, the plan is as cheap as the best schedule.

    These tiny cases try every order of hold and normal use by hand-written physics,
    for an inverter that charges from the sun during a hold and for one that does not.
    What is left at the end counts at the lowest price, less the loss of taking it out.
    """

    def cost(holds: tuple[bool, ...]) -> float:
        energy, total = 1.5, 0.0
        for hour, hold in zip(day, holds, strict=True):
            energy, paid = used(energy, hour, hold, idle)
            total += paid
        return total - 0.10 * EFF * energy

    energy, previous, made = 1.5, None, []
    for i, hour in enumerate(day):
        plan = plan_battery(
            slots(day[i:]), energy * 10, SPEC, LIMITS, previous=previous
        )
        previous = plan.action
        assert previous in (HOLD, SELF_USE)
        made.append(previous == HOLD)
        energy, _ = used(energy, hour, made[-1], idle)
    assert made[0]  # the cheap start is a hold, so there is something to end
    best = min(cost(holds) for holds in product((True, False), repeat=len(day)))
    assert cost(tuple(made)) == pytest.approx(best, abs=0.001)
