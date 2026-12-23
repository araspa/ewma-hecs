# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car's own charge limit: raised while HECS charges it, then put back."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import House
from .test_cars import AMPS, TRACKER, Charger, begin, choose

LIMIT = "input_number.test_limit"


class LimitCharger(Charger):
    """A charger, and a car with its own charge limit at 80%."""

    async def add(self) -> None:
        """The usual helpers, and the car's limit."""
        hass = self.house.hass
        assert await async_setup_component(
            hass, "input_boolean", {"input_boolean": {"test_charger": {}}}
        )
        amps = {"min": 5, "max": 32, "step": 1, "initial": 32}
        limit = {"min": 50, "max": 100, "step": 5, "initial": 80}
        assert await async_setup_component(
            hass,
            "input_number",
            {"input_number": {"test_amps": amps, "test_limit": limit}},
        )
        assert await async_setup_component(
            hass, "input_button", {"input_button": {"test_wake": {}}}
        )
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def car(house: House) -> LimitCharger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


def writes(house: House) -> list[float]:
    """The values HECS wrote into the car's limit."""
    return [
        data["value"]
        for name, data in house.calls
        if name == "input_number.set_value" and data.get("entity_id") == LIMIT
    ]


def limit(house: House) -> float:
    state = house.hass.states.get(LIMIT)
    assert state is not None
    return float(state.state)


async def target(house: House, value: float) -> None:
    await house.call(
        "number.set_value", house.entity("number", "car_car_target"), value=value
    )


async def test_raised_while_charging_then_put_back(
    house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert car.on
    assert writes(house) == [95.0]  # up to the limit's own step
    assert limit(house) == 95
    car.plugged = False
    await house.minutes(2)
    assert writes(house) == [95.0, 80.0]
    assert limit(house) == 80
    await house.minutes(10)
    assert writes(house) == [95.0, 80.0]


@pytest.mark.parametrize("manual", [False, True])
async def test_tracked_limit_waits_for_home(
    hass: HomeAssistant, house: House, car: LimitCharger, manual: bool
) -> None:
    """A raise and its later restore both wait for a positive home reading."""
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await target(house, 92)
    await house.minutes(2)
    assert writes(house) == []
    hass.states.async_set(TRACKER, "home")
    await house.minutes(2)
    assert writes(house) == [95.0]
    hass.states.async_set(TRACKER, "unavailable")
    await house.control(False)
    await house.minutes(2)
    assert writes(house) == [95.0]
    if manual:
        await house.call("input_number.set_value", LIMIT, value=60)
    hass.states.async_set(TRACKER, "home")
    await house.minutes(3)
    assert writes(house) == [95.0, 60.0 if manual else 80.0]


async def test_watch_only_never_raises(house: House, car: LimitCharger) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.control(False)
    house.calls.clear()
    await house.minutes(10)
    assert writes(house) == []
    assert limit(house) == 80


async def test_watch_only_still_puts_back(house: House, car: LimitCharger) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    await house.control(False)
    await house.minutes(2)
    assert writes(house) == [95.0, 80.0]


async def test_a_lower_limit_is_left_alone(house: House, car: LimitCharger) -> None:
    """The car's limit already covers the target: nothing to raise."""
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 70)
    await choose(house, "now")
    await house.minutes(5)
    assert writes(house) == []


async def test_put_back_after_a_restart(
    hass: HomeAssistant, house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert writes(house) == [95.0]  # still raised, nothing written twice
    car.plugged = False
    await house.minutes(2)
    assert writes(house) == [95.0, 80.0]


async def test_a_change_by_hand_wins(house: House, car: LimitCharger) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    await house.call("input_number.set_value", LIMIT, value=60)
    await house.minutes(5)
    assert writes(house) == [95.0, 60.0]  # only the owner's own write
    car.plugged = False
    await house.minutes(2)
    assert limit(house) == 60


async def test_an_unknown_limit_is_never_written(
    house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    house.hass.states.async_set(LIMIT, "unavailable")
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(5)
    assert writes(house) == []


async def test_without_a_limit_nothing_changes(house: House, car: LimitCharger) -> None:
    """A car set up before this option writes to no limit."""
    await begin(house, "2026-06-10T20:00")
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(5)
    assert car.on
    assert writes(house) == []


async def test_put_back_when_hecs_is_turned_off(
    hass: HomeAssistant, house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    assert house.entry
    await hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, ConfigEntryDisabler.USER
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert limit(house) == 80


async def test_stays_raised_while_charging_pauses(
    house: House, car: LimitCharger
) -> None:
    """A pause, like a cloud on spare sun, does not write the car's limit twice."""
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert car.on
    await choose(house, "solar")  # after dark: nothing to charge on
    await house.minutes(5)
    assert not car.on
    assert writes(house) == [95.0]
    car.plugged = False
    await house.minutes(2)
    assert writes(house) == [95.0, 80.0]


@pytest.mark.parametrize("manual", [False, True])
async def test_tracked_removed_limit_waits_across_restart(
    hass: HomeAssistant, house: House, car: LimitCharger, manual: bool
) -> None:
    """Removing settings cannot bypass the tracker or undo a later manual edit."""
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await target(house, 92)
    await house.minutes(2)
    assert writes(house) == [95.0]
    hass.states.async_set(TRACKER, "not_home")
    entry = house.entry
    assert entry
    (sub,) = [s for s in entry.subentries.values() if s.subentry_type == "car"]
    hass.config_entries.async_remove_subentry(entry, sub.subentry_id)
    for _ in range(2):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        await house.minutes(1)
        assert writes(house) == [95.0]
    if manual:
        await house.call("input_number.set_value", LIMIT, value=65)
    hass.states.async_set(TRACKER, "home")
    await house.minutes(2)
    assert writes(house) == [95.0, 65.0 if manual else 80.0]
    assert not house.hub.care.orphans


async def test_put_back_when_the_limit_is_taken_out_of_the_settings(
    hass: HomeAssistant, house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    entry = house.entry
    assert entry
    (sub,) = [s for s in entry.subentries.values() if s.subentry_type == "car"]
    data = {k: v for k, v in sub.data.items() if k != "limit_entity"}
    hass.config_entries.async_update_subentry(entry, sub, data=data)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert limit(house) == 80
    assert writes(house) == [95.0, 80.0]
    await house.minutes(10)
    assert writes(house) == [95.0, 80.0]  # once, then forgotten


async def test_reassigned_or_unproven_limit_is_never_restored(
    hass: HomeAssistant, house: House, car: LimitCharger
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    hass.states.async_set("device_tracker.former", "home")
    care = house.hub.care
    for record in (
        [LIMIT, 60, "device_tracker.former", 80],
        [AMPS, 16, "device_tracker.former", 32],
        [LIMIT, 60, "device_tracker.former", None],
    ):
        care.adopt_orphans({"limit_orphans": [record]}, house.hub.cars)
        assert not care.orphans
    vehicle = house.hub.cars["car"]
    saved = {
        "tracker": "device_tracker.former",
        "limit_entity": LIMIT,
        "limit": {"saved": 60, "written": 80},
    }
    vehicle.restore(saved)
    care.adopt_orphans({"cars": {"car": saved}}, house.hub.cars)
    assert not vehicle.limit.held
    assert not care.orphans
    assert writes(house) == []
