# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Be ready for when the car usually leaves, learnt from where it is."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from .common import TOU, House, at
from .test_cars import Charger, begin

TRACKER = "device_tracker.test_car"
# 2026-06-10 is a Wednesday (2). Thursday (3) has a habit of leaving at 06:00.
HABIT = {"days": {"3": [360, 362, 365]}}


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


def status(house: House) -> dict[str, object]:
    return house.attributes("sensor", "car_car_status")


async def test_it_learns_when_the_car_leaves(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T06:00", tracker=TRACKER)
    await house.minutes(60)
    hass.states.async_set(TRACKER, "not_home")
    await house.minutes(2)
    assert house.hub.cars["car"].depart.days == {2: [420]}


async def test_ready_for_the_usual_time(house: House, car: Charger) -> None:
    car.soc = 50
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, learn_ready=True)
    hub_car = house.hub.cars["car"]
    hub_car.depart.load(HABIT)
    house.hub.replan()
    await house.minutes(2)
    assert status(house)["usual_leave"] == {"Thursday": "06:00"}
    assert status(house)["ready_by_used"] == "05:45"
    await house.jump(at("2026-06-10T23:55"))
    await house.tick(173, seconds=120)  # to 05:41
    assert car.soc >= 79.5


async def test_off_by_default(house: House, car: Charger) -> None:
    """Habits are learnt, but Ready by is used until the owner turns this on."""
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU)
    house.hub.cars["car"].depart.load(HABIT)
    await house.minutes(1)
    assert status(house)["ready_by_used"] == "07:00"
    assert status(house)["usual_leave"] == {"Thursday": "06:00"}


async def test_too_few_days_uses_ready_by(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, learn_ready=True)
    house.hub.cars["car"].depart.load({"days": {"3": [360, 362]}})
    await house.minutes(1)
    assert status(house)["ready_by_used"] == "07:00"
    assert status(house)["usual_leave"] == {}


async def test_an_unknown_place_learns_nothing(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T06:00", tracker=TRACKER)
    await house.minutes(60)
    hass.states.async_set(TRACKER, "unavailable")
    await house.minutes(5)
    hass.states.async_set(TRACKER, "home")
    await house.minutes(5)
    assert house.hub.cars["car"].depart.days == {}


async def test_habits_survive_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T18:00", learn_ready=True)
    house.hub.cars["car"].depart.load(HABIT)
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.cars["car"].depart.samples(3) == 3
