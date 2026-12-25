# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An entry and saved state from before the safety features load and change nothing."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.guard import UNTESTED, UNTESTED_ID, UNTESTED_NOTE

from .common import FLAT, FRONIUS, House
from .test_selftest import notes

NEW_KEYS = ("curtail", "export_control", "warning_entities", "gust_weather")


async def test_an_old_entry_and_old_saved_state(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    house.load = 1.0
    await house.add_inverter()
    entry = await house.start({**FRONIUS, "plan": FLAT})
    assert not any(key in entry.options for key in NEW_KEYS)
    await house.control()
    await house.minutes(5)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Saved by the version before: no guard key at all.
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    saved.pop("guard")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hub = house.hub
    assert hub.control
    guard = hub.guard
    assert guard.trial_until is None
    assert guard.trial_pending is False
    assert guard.released is False
    assert guard.storm_source is None
    assert guard.selftest.results == []
    assert not guard.outside.aside(0.0)
    assert not guard.storm_on()
    assert guard.curtail.state == "off"
    assert guard.curtail.pending is None
    # Every key the new version keeps is there after the first save.
    assert set(guard.dump()) == {
        "selftest",
        "outside",
        "curtail",
        "storm",
        "storm_source",
        "trial",
        "released",
        "quiet",
        "tested_for",
        "modes",
    }
    calls = len(house.calls)
    await house.minutes(20)
    names = {name for name, _ in house.calls[calls:]}
    assert names <= {
        "input_select.select_option",
        "input_number.set_value",
        "switch.turn_on",
    }
    assert "weather.get_forecasts" not in names
    # The new entities that need a new option are not there.
    registry = er.async_get(hass)
    for domain, key in (
        ("binary_sensor", "selling_stopped"),
        ("binary_sensor", "storm_watch"),
        ("number", "storm_reserve"),
    ):
        assert (
            registry.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
            is None
        )
    assert house.state("binary_sensor", "stepped_aside") == "off"
    assert house.state("sensor", "control_test") == "not_run"


async def test_an_update_with_control_on_notes_the_missing_test_only(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    house.load = 1.0
    await house.add_inverter()
    entry = await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(2)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Saved by the version before, with control on.
    hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"].pop("guard")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hub = house.hub
    assert hub.control
    assert hub.guard.quiet
    # Information only: a note on screen, and no new problem.
    assert notes(hass)[UNTESTED_ID] == UNTESTED_NOTE
    await house.minutes(40)
    assert "untested" not in hub.data.problems
    assert house.state("binary_sensor", "problem") == "off"
    assert "hecs_health" not in notes(hass)
    # Still quiet after a restart.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.guard.quiet
    await house.minutes(2)
    assert "untested" not in house.hub.data.problems
    # The owner turns control on again: the full alert from now on.
    await house.control(on=False)
    await house.control()
    await house.minutes(2)
    assert not house.hub.guard.quiet
    assert house.hub.data.problems["untested"] == UNTESTED


async def test_a_new_house_with_control_on_gets_the_full_alert(
    hass: HomeAssistant, house: House
) -> None:
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(2)
    assert not house.hub.guard.quiet
    assert house.hub.data.problems["untested"] == UNTESTED
    # A reminder, not a fault: the problem sensor stays off.
    assert house.state("binary_sensor", "problem") == "off"
    assert UNTESTED_ID not in notes(hass)


async def test_garbage_in_the_saved_guard_is_ignored(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    entry = await house.start({"plan": FLAT})
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["guard"] = {
        "selftest": "x",
        "outside": [1, 2],
        "curtail": {"state": "on", "saved": "lots"},
        "storm": {"found_at": "soon", "text": 5},
        "trial": {"until": float("inf"), "pending": "yes", "orders": -3},
        "storm_source": 7,
        "released": "yes",
        # Keys no version reads any more are left alone.
        "owed": -10,
        "owed_tries": 10**400,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    guard = house.hub.guard
    assert guard.trial_until is None
    assert guard.trial_pending is False
    assert guard.released is False
    assert guard.storm_source is None
    assert guard.curtail.state == "off"
    assert guard.curtail.pending is None
    assert "owed" not in guard.dump()
    await house.minutes(2)
    assert house.hub.last_update_success
