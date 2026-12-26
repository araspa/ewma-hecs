# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A load gets another switch, or is deleted, while HECS is not loaded."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from . import test_load_boost as boost
from .common import House, at
from .insight_helpers import notes
from .test_audit_clife_a import OTHER_TANK, edit, enable
from .test_audit_coord_life import OFF, ON, start_again, stop, wrap
from .test_audit_ctl_b import LEFT_ON, OTHER, sunny_pump
from .test_loads import PUMP

STARTED = (ON, {"entity_id": PUMP})
STOPPED = (OFF, {"entity_id": PUMP})


def delete(house: House) -> None:
    """The owner deletes the pump while HECS does not run."""
    assert house.entry
    assert house.hass.config_entries.async_remove_subentry(house.entry, "pump")


def second_load(house: House) -> None:
    """The old plug now belongs to a new load."""
    assert house.entry
    data = {"name": "Test fan", "kind": "other", "entity": PUMP, "kw": 1.0}
    house.hass.config_entries.async_add_subentry(
        house.entry,
        ConfigSubentry(
            data=MappingProxyType(data),
            subentry_id="fan",
            subentry_type="load",
            title="Test fan",
            unique_id=None,
        ),
    )


def second_car(house: House) -> None:
    """The old plug now belongs to the charger of a car."""
    assert house.entry
    data = {
        "name": "Test car",
        "tracker": "device_tracker.parked",
        "switch": PUMP,
        "volts": 230,
        "phases": 1,
        "min_amps": 6,
        "max_amps": 32,
        "car_kwh": 60,
    }
    house.hass.config_entries.async_add_subentry(
        house.entry,
        ConfigSubentry(
            data=MappingProxyType(data),
            subentry_id="car",
            subentry_type="car",
            title="Test car",
            unique_id=None,
        ),
    )


async def running(house: House) -> None:
    """HECS has the pump on, on spare sun. After that the sun is gone."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    assert house.sent() == [STARTED]
    house.pv = 0.0
    house.calls.clear()


async def left_behind(house: House) -> None:
    """The plug is away while HECS is disabled, and then the pump gets another one."""
    await running(house)
    house.hass.states.async_set(PUMP, "unavailable")
    await enable(house, False)
    assert house.sent() == []  # HECS could not switch it off
    edit(house, "pump", entity=OTHER)
    house.freezer.tick(3600)
    house.report()


@pytest.mark.parametrize("change", ["another_plug", "deleted"])
async def test_lead_85_the_old_switch_is_switched_off_once(
    house: House, change: str
) -> None:
    """A switch that HECS turned on and no longer runs is turned off, one time."""
    await running(house)
    await stop(house)
    if change == "deleted":
        delete(house)
    else:
        edit(house, "pump", entity=OTHER)
    await start_again(house)
    await house.minutes(2)
    assert house.sent() == [STOPPED]
    assert house.hass.states.is_state(PUMP, "off")
    # From here on it is a switch like any other in the house.
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(25)
    assert house.sent() == [STOPPED, STARTED]
    assert LEFT_ON not in notes(house.hass)


@pytest.mark.parametrize("why", ["by_hand", "new_load", "new_car", "off_already"])
async def test_lead_85_a_switch_that_is_not_ours_to_stop_is_left(
    house: House, why: str
) -> None:
    """HECS sends nothing for a start by hand, a plug that is used again, or one off."""
    if why == "by_hand":
        await sunny_pump(house)
        await house.call("input_boolean.turn_on", PUMP)
        await house.control()
        await house.minutes(6)
        house.pv = 0.0
        house.calls.clear()
    else:
        await running(house)
    await stop(house)
    edit(house, "pump", entity=OTHER)
    if why == "new_load":
        second_load(house)
    elif why == "new_car":
        second_car(house)
    elif why == "off_already":
        house.hass.states.async_set(PUMP, "off")
    await start_again(house)
    await house.minutes(2)
    if why == "off_already":  # and a later start is somebody else's
        house.hass.states.async_set(PUMP, "on")
    await house.minutes(25)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")
    assert LEFT_ON not in notes(house.hass)


@pytest.mark.parametrize("control", [True, False], ids=["control", "control_off"])
async def test_lead_85_a_plug_that_was_away_is_switched_off_when_it_is_back(
    house: House, control: bool
) -> None:
    """The plug was away while HECS was disabled, and answers soon after the start."""
    await left_behind(house)
    await enable(house, True)
    await house.control(on=control)
    house.calls.clear()
    await house.minutes(3)
    assert house.sent() == []
    house.hass.states.async_set(PUMP, "on")
    await house.minutes(25)
    assert house.sent() == [STOPPED]
    assert LEFT_ON not in notes(house.hass)


async def test_lead_85_a_plug_that_stays_away_is_told_and_forgotten(
    house: House,
) -> None:
    """After ten minutes HECS tells the owner, and never switches it any more."""
    await left_behind(house)
    await enable(house, True)
    await house.minutes(9)
    assert LEFT_ON not in notes(house.hass)
    await house.minutes(2)
    assert PUMP in notes(house.hass)[LEFT_ON]
    house.hass.states.async_set(PUMP, "on")
    await house.minutes(25)
    assert house.sent() == []


async def test_lead_85_a_reload_does_not_forget_it_without_a_word(house: House) -> None:
    """HECS stops while it still waits for the old plug, so it tells the owner."""
    await left_behind(house)
    await enable(house, True)
    await house.minutes(2)
    assert LEFT_ON not in notes(house.hass)
    await stop(house)
    assert PUMP in notes(house.hass)[LEFT_ON]
    assert house.sent() == []


async def test_lead_85_a_refused_command_is_not_repeated(house: House) -> None:
    """One command, also when the plug refuses it. Then the owner is told."""
    await running(house)
    await stop(house)
    edit(house, "pump", entity=OTHER)

    async def refuse(_call: ServiceCall) -> None:
        raise HomeAssistantError("no answer")

    wrap(house, OFF, refuse)
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == [STOPPED]
    assert PUMP in notes(house.hass)[LEFT_ON]


async def test_lead_85_watch_only_sends_nothing_and_tells(house: House) -> None:
    """In Watch only HECS sends nothing, and says what it left on."""
    await running(house)
    await stop(house)
    edit(house, "pump", entity=OTHER)
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await start_again(house)
    assert house.hub.watch_only
    await house.minutes(25)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")
    assert PUMP in notes(house.hass)[LEFT_ON]


@pytest.mark.parametrize("setting", [70, 55], ids=["ours", "by_hand"])
async def test_lead_85_the_old_tank_gets_its_own_temperature_back(
    hass: HomeAssistant, house: House, setting: int
) -> None:
    """HECS raised the old tank from 60 to 70. Only that 70 is put back to 60."""
    await boost.sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert boost.writes(house) == [70]
    await stop(house)
    old = hass.states.get(boost.TANK)
    assert old
    hass.states.async_set(
        boost.TANK, old.state, {**old.attributes, "temperature": setting}
    )
    hass.states.async_set(
        OTHER_TANK, "off", {"temperature": 65, "min_temp": 40, "max_temp": 80}
    )
    edit(house, "tank", entity=OTHER_TANK)
    house.pv = 0.0
    house.calls.clear()
    await start_again(house)
    await house.minutes(25)
    heater = [f"water_heater.{x}" for x in ("turn_on", "turn_off", "set_temperature")]
    back = {"entity_id": boost.TANK, "temperature": 60}
    assert house.sent(*heater) == [
        ("water_heater.turn_off", {"entity_id": boost.TANK}),
        *([("water_heater.set_temperature", back)] if setting == 70 else []),
    ]
    assert boost.setting(hass) == (60 if setting == 70 else 55)
    assert LEFT_ON not in notes(hass)


async def test_lead_85_an_old_air_conditioner_is_switched_off(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """A unit behind a climate entity is switched off with its own kind of command."""
    unit = "climate.old_unit"

    async def set_mode(call: ServiceCall) -> None:
        hass.states.async_set(unit, call.data["hvac_mode"])

    hass.services.async_register("climate", "set_hvac_mode", set_mode)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    await sunny_pump(house)
    await stop(house)
    delete(house)
    assert house.entry
    saved = hass_storage[f"hecs.{house.entry.entry_id}"]["data"]
    saved["loads"] = {"gone": {"ours": True, "last_on": True, "entity": unit}}
    hass.states.async_set(unit, "cool")
    house.calls.clear()
    await start_again(house)
    await house.minutes(12)
    names = {f"climate.{x}" for x in ("turn_on", "turn_off", "set_hvac_mode")}
    assert house.sent(*names, ON, OFF) == [
        ("climate.set_hvac_mode", {"entity_id": unit, "hvac_mode": "off"})
    ]
    assert LEFT_ON not in notes(hass)
