# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Deleting, disabling and re-wiring what HECS is running, and numbers it refuses."""

from __future__ import annotations

import contextlib
import logging
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from . import test_car_limit as car_limit
from . import test_load_boost as boost
from .common import CHARGING, FLAT, FRONIUS, MODE, NORMAL, House, at, part
from .test_car_limit import LIMIT, LimitCharger
from .test_cars import CAR, SWITCH, TRACKER, Charger, begin, choose
from .test_loads import PUMP, device, pump
from .test_safety_net import charging, running_pump

OTHER = "input_boolean.other_plug"
LEFT_ON = "hecs_left_on"


async def settle(hass: HomeAssistant) -> None:
    """Let a reload that somebody's change started run to its end."""
    await hass.async_block_till_done(wait_background_tasks=True)


async def delete(house: House, key: str) -> None:
    """Delete one car or load, as its owner would."""
    assert house.entry is not None
    assert house.hass.config_entries.async_remove_subentry(house.entry, key)
    await settle(house.hass)
    assert house.entry.state is ConfigEntryState.LOADED


async def change(house: House, key: str, **data: Any) -> None:
    """Change the answers of one car or load, as its owner would."""
    assert house.entry is not None
    sub = house.entry.subentries[key]
    house.hass.config_entries.async_update_subentry(
        house.entry, sub, data={**sub.data, **data}
    )
    await settle(house.hass)
    assert house.entry.state is ConfigEntryState.LOADED


async def sunny_pump(house: House) -> None:
    """A pump that HECS runs on spare sun, and a second plug it knows nothing of."""
    hass = house.hass
    plugs = {"test_pump": {}, "other_plug": {}}
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": plugs})
    house.extra = lambda: 1.0 if hass.states.is_state(PUMP, "on") else 0.0
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 5.0
    await house.start(parts=[pump()])


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    found = Charger(house)
    house.soc = 100
    await found.add()
    return found


# ------------------------------------------------ control-09: deleted or re-wired


async def test_control_09_a_deleted_load_is_switched_off(house: House) -> None:
    """HECS switches off what it started before it forgets that it exists."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    assert house.sent() == [("input_boolean.turn_on", {"entity_id": PUMP})]
    house.calls.clear()
    await delete(house, "pump")
    await house.minutes(60)
    assert house.sent() == [("input_boolean.turn_off", {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    assert LEFT_ON not in house.hass.data.get("persistent_notification", {})


async def test_control_09_a_load_started_by_hand_is_left_on(house: House) -> None:
    """Deleting a load that a person switched on does not switch it off."""
    await sunny_pump(house)
    await house.call("input_boolean.turn_on", PUMP)
    await house.control()
    await house.minutes(6)
    house.calls.clear()
    await delete(house, "pump")
    await house.minutes(10)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_control_09_another_plug_is_not_taken_for_the_old_one(
    house: House,
) -> None:
    """The old plug is switched off. The new one was switched on by hand and stays on."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    assert house.hass.states.is_state(PUMP, "on")
    await house.call("input_boolean.turn_on", OTHER)
    house.calls.clear()
    await change(house, "pump", entity=OTHER)
    house.pv = 0.0
    await house.minutes(40)
    assert house.sent() == [("input_boolean.turn_off", {"entity_id": PUMP})]
    assert house.hass.states.is_state(OTHER, "on")


async def test_control_09_another_setting_leaves_the_load_running(house: House) -> None:
    """A change that keeps the same switch does not interrupt the run."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    house.calls.clear()
    await change(house, "pump", name="Renamed pump")
    await house.minutes(3)
    assert house.sent() == []
    assert house.hub.loads["pump"].control.ours


async def test_control_09_a_deleted_tank_gets_its_own_setting_back(
    hass: HomeAssistant, house: House
) -> None:
    """A tank that HECS set hotter gets the owner's temperature back when deleted."""
    await boost.sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert boost.writes(house) == [70]  # 60, and 10 extra on spare sun
    await delete(house, "tank")
    await house.minutes(60)
    assert boost.writes(house) == [70, 60]
    assert boost.setting(hass) == 60
    assert hass.states.is_state(boost.TANK, "off")


async def test_control_09_a_tank_set_by_hand_is_left_alone(
    hass: HomeAssistant, house: House
) -> None:
    """A temperature the owner chose since then is not written over."""
    await boost.sunny(hass, house)
    await house.control()
    await house.minutes(5)
    await house.call("water_heater.set_temperature", boost.TANK, temperature=55)
    await delete(house, "tank")
    await house.minutes(10)
    assert boost.writes(house) == [70, 55]  # the 55 is the owner's own


async def test_control_09_a_deleted_car_stops_charging(
    house: House, charger: Charger
) -> None:
    """A charge that HECS started ends when its car is deleted."""
    house.pv = 8.0
    await begin(house, "2026-06-10T11:00", "now")
    await house.minutes(3)
    assert charger.on
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(60)
    assert charger.said() == [("off", None)]
    assert not charger.on


async def test_control_09_a_car_charged_by_hand_is_left_charging(
    house: House, charger: Charger
) -> None:
    """A charge that a person started goes on when its car is deleted."""
    await begin(house, "2026-06-10T20:00")
    await house.call("input_boolean.turn_on", SWITCH)
    await house.minutes(3)
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(10)
    assert charger.said() == []
    assert charger.on


async def test_control_09_a_car_with_another_charger_stops_the_old_one(
    house: House, charger: Charger
) -> None:
    """The charger HECS switched on is switched off when the car gets another one."""
    assert charger
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(3)
    assert charger.on
    house.calls.clear()
    await change(house, "car", switch="switch.another_charger")
    offs = [d for n, d in house.calls if n == "input_boolean.turn_off"]
    assert offs == [{"entity_id": CAR["switch"]}]


async def test_control_09_a_load_that_does_not_answer_is_told(house: House) -> None:
    """When HECS cannot stop what it leaves behind, it tells the owner."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)

    async def dead(_call: ServiceCall) -> None:
        raise HomeAssistantError("no answer")

    house.hass.services.async_register("input_boolean", "turn_off", dead)
    await delete(house, "pump")
    notes = house.hass.data["persistent_notification"]
    assert LEFT_ON in notes
    assert "Test pump" in notes[LEFT_ON]["message"]


# ------------------------------------------- lead-09: a device that does not answer


async def lost(_call: ServiceCall) -> None:
    """The way a lost network shows when an integration does not catch it."""
    raise ConnectionError("The plug is away")


def complaints(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
    """What HECS wrote in the log that is more than information."""
    return [
        (r.levelname, r.getMessage())
        for r in caplog.records
        if r.levelno >= logging.WARNING and "hecs" in r.name
    ]


# One line for the one order that was sent. It is a warning, not an error: a lost
# connection is an expected failure since 44897dd "Treat any error from a charger or
# load as a failed command". Before that, coordinator._send logged it as an error.
PLUG_AWAY = ("WARNING", "Test pump: Could not switch it: The plug is away")
PUMP_OFF = ("input_boolean.turn_off", {"entity_id": PUMP})


@pytest.mark.parametrize("answers", [True, False])
async def test_lead_09_deleting_hecs_deletes_its_files_whatever_happens(
    house: House,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    answers: bool,
) -> None:
    """What HECS learned is deleted with it, also when a plug does not answer."""
    await running_pump(house)
    if not answers:
        house.hass.services.async_register("input_boolean", "turn_off", lost)
    assert house.entry is not None
    await house.hub.async_save()
    assert [k for k in hass_storage if k.startswith("hecs.")]
    house.calls.clear()
    await house.hass.config_entries.async_remove(house.entry.entry_id)
    await settle(house.hass)
    assert [k for k in hass_storage if k.startswith("hecs.")] == []
    assert house.sent() == [PUMP_OFF]
    assert complaints(caplog) == ([] if answers else [PLUG_AWAY])
    caplog.clear()


@pytest.mark.parametrize("answers", [True, False])
async def test_lead_09_disabling_hecs_gives_the_battery_back_whatever_happens(
    house: House, caplog: pytest.LogCaptureFixture, answers: bool
) -> None:
    """A plug that does not answer never keeps the battery charging from the grid."""
    plugs = {"input_boolean": {"test_pump": {}}}
    assert await async_setup_component(house.hass, "input_boolean", plugs)
    await charging(house, [pump()])
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick(2)
    assert house.hass.states.is_state(PUMP, "on")
    if not answers:
        house.hass.services.async_register("input_boolean", "turn_off", lost)
    assert house.entry is not None
    house.calls.clear()
    with contextlib.suppress(Exception):
        await house.hass.config_entries.async_set_disabled_by(
            house.entry.entry_id, ConfigEntryDisabler.USER
        )
    await settle(house.hass)
    assert house.mode == NORMAL
    assert house.entry.state is ConfigEntryState.NOT_LOADED
    # The battery first, then the pump, each asked once.
    normal = {"entity_id": MODE, "option": NORMAL}
    assert house.sent() == [("input_select.select_option", normal), PUMP_OFF]
    assert complaints(caplog) == ([] if answers else [PLUG_AWAY])
    caplog.clear()


# ------------------------------------------------- control-11: not a real number


def mode_action(option: str) -> list[dict[str, Any]]:
    """The owner's own action that sets the inverter to a mode."""
    return [
        {
            "action": "input_select.select_option",
            "target": {"entity_id": MODE},
            "data": {"option": option},
        }
    ]


@pytest.mark.parametrize("value", [35.0, float("nan")])
async def test_control_11_the_battery_is_given_back_whatever_the_reserve(
    house: House, value: float
) -> None:
    """A reserve that is not a number never keeps the battery charging."""
    house.freezer.move_to(at("2026-06-10T18:00:10"))
    house.soc, house.load = 45, 2.0
    await house.add_inverter()
    actions = {
        "self_use": mode_action(NORMAL),
        "charge": mode_action(CHARGING),
        "hold": mode_action("block_discharging"),
    }
    await house.start({"inverter": "custom", "plan": FLAT, "inverter_actions": actions})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(3)
    assert house.mode == CHARGING
    with contextlib.suppress(ServiceValidationError):
        await house.call(
            "number.set_value", house.entity("number", "reserve"), value=value
        )
    await house.minutes(2)
    await house.control(False)
    await house.minutes(10)
    assert house.mode == NORMAL
    assert not house.hub.battery.owned


@pytest.mark.parametrize(
    "key",
    ["reserve", "storm_reserve", "battery_goal", "car_car_target", "car_grid_limit"],
)
async def test_control_11_a_number_has_to_be_a_number(house: House, key: str) -> None:
    """A value nobody can calculate with is refused, and the setting stays as it was."""
    parts = [part("car", "car", "Test car", CAR)]
    await house.start({**FRONIUS, "plan": FLAT, "storm": "binary_sensor.storm"}, parts)
    entity = house.entity("number", key)
    await house.call("number.set_value", entity, value=60)
    assert float(house.state("number", key)) == 60
    refused = False
    try:
        await house.call("number.set_value", entity, value=float("nan"))
    except ServiceValidationError:
        refused = True
    await house.tick()
    assert (refused, house.state("number", key)) == (True, "60.0")


# -------------------------------------- control-15: a limit whose entity comes late


@pytest.fixture
async def limited(house: House) -> LimitCharger:
    """A charger, and a car with its own charge limit at 80%."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.mark.parametrize("late", [False, True])
async def test_control_15_a_raised_limit_waits_for_a_late_entity(
    hass: HomeAssistant, house: House, limited: LimitCharger, late: bool
) -> None:
    """The owner's limit stays owed while its entity is not there yet."""
    assert limited
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await car_limit.target(house, 92)
    await choose(house, "solar")
    await house.minutes(2)
    assert car_limit.writes(house) == [95.0]  # 92, up to the limit's own step
    # Deleted while the car is away, so its 80 is still owed.
    hass.states.async_set(TRACKER, "not_home")
    await delete(house, "car")
    assert car_limit.writes(house) == [95.0]
    # Home Assistant starts again, and the car's own integration comes last.
    there = hass.states.get(LIMIT)
    assert there is not None
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    if late:
        hass.states.async_remove(LIMIT)
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await settle(hass)
    await house.minutes(1)
    hass.states.async_set(LIMIT, there.state, there.attributes)
    hass.states.async_set(TRACKER, "home")
    await house.minutes(2)
    assert car_limit.writes(house) == [95.0, 80.0]
    assert car_limit.limit(house) == 80
    await house.minutes(10)
    assert car_limit.writes(house) == [95.0, 80.0]  # once, then forgotten
