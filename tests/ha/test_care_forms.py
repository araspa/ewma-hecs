# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The car and load forms: grid limit, part sun, leaving, limit, timer, boost, pool."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.care import car_mapping_conflicts
from custom_components.hecs.const import DOMAIN

from .common import BASE
from .test_config_flow import EN, Walk, part

SETUP = "custom_components.hecs.async_setup_entry"
UNLOAD = "custom_components.hecs.async_unload_entry"


@pytest.fixture
def house_entry(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> MockConfigEntry:
    """HECS, already set up but not running."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr(SETUP, started)
    monkeypatch.setattr(UNLOAD, started)
    made = MockConfigEntry(domain=DOMAIN, title="HECS", options=dict(BASE))
    made.add_to_hass(hass)
    return made


async def test_a_new_car_keeps_one_limit_by_default(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer("charger", switch="switch.charger", plugged="binary_sensor.cable")
    assert walk.errors == {"tracker": "vehicle_location"}
    await walk.answer("charger", tracker="device_tracker.runabout")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    data = walk.result["data"]
    assert data["grid_soc"] == 100
    assert data["sun_share"] == 100
    assert data["learn_ready"] is False
    for key in ("limit_entity", "timer_start", "timer_end"):
        assert key not in data


async def test_a_car_with_every_choice(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer(
        "charger",
        plugged="binary_sensor.cable",
        grid_soc=60,
        sun_share=50,
        learn_ready=True,
        limit_entity="number.car_limit",
        timer_start="time.car_start",
        timer_end="time.car_end",
    )
    assert walk.errors == {"tracker": "vehicle_location"}
    await walk.answer("charger", tracker="binary_sensor.runabout_at_home")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"]["tracker"] == "binary_sensor.runabout_at_home"
    data = walk.result["data"]
    assert (data["grid_soc"], data["sun_share"], data["learn_ready"]) == (60, 50, True)
    assert data["limit_entity"] == "number.car_limit"


async def test_a_timer_needs_both_ends(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer(
        "charger", plugged="binary_sensor.cable", timer_start="time.car_start"
    )
    assert walk.errors == {"timer_end": "both_timers"}


async def test_extra_heat_needs_a_water_heater(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "load")
    await walk.answer("user", name="Tank", kind="hot_water")
    await walk.answer("details", entity="switch.tank", boost=10)
    assert walk.errors == {"boost": "boost_needs_thermostat"}
    await walk.answer("details", entity="water_heater.tank", boost=10)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"]["boost"] == 10


async def test_a_pool_takes_a_water_probe(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "load")
    await walk.answer("user", name="Pump", kind="pool")
    fields = {str(k) for k in walk.result["data_schema"].schema}
    assert "water_temp" in fields
    assert "boost" not in fields
    await walk.answer("details", entity="switch.pump", water_temp="sensor.pool")
    assert walk.result["data"]["water_temp"] == "sensor.pool"


async def test_only_hot_water_and_air_con_offer_extra_heat(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    walk = await part(hass, house_entry, "load")
    await walk.answer("user", name="Thing", kind="other")
    fields = {str(k) for k in walk.result["data_schema"].schema}
    assert not fields & {"boost", "water_temp"}
    walk = await part(hass, house_entry, "load")
    await walk.answer("user", name="Air", kind="ac")
    assert "boost" in {str(k) for k in walk.result["data_schema"].schema}


def test_the_words() -> None:
    """Plain words, no full stop in names, units with numbers."""
    car = EN["config_subentries"]["car"]["step"]["charger"]
    load = EN["config_subentries"]["load"]["step"]["details"]
    names = [
        *(
            car["sections"]["charging"]["data"][k]
            for k in ("grid_soc", "sun_share", "learn_ready", "limit_entity")
        ),
        *(car["sections"]["driver"]["data"][k] for k in ("timer_start", "timer_end")),
        load["data"]["boost"],
        load["data"]["water_temp"],
        EN["entity"]["number"]["grid_limit"]["name"],
        EN["entity"]["sensor"]["last_charge"]["name"],
    ]
    for name in names:
        assert not name.endswith(".")
    texts = [
        *names,
        *car["data_description"].values(),
        *(
            text
            for group in car["sections"].values()
            for text in group.get("data_description", {}).values()
        ),
        *load["data_description"].values(),
    ]
    for text in texts:
        for banned in ("\u2014", "\u2013", "\u2192", "!", "please", "http"):
            assert banned not in text.lower(), (banned, text)
    assert EN["entity"]["number"]["grid_limit"]["name"] == "Grid limit"
    assert EN["entity"]["sensor"]["last_charge"]["name"] == "Last charge"


async def test_vehicle_entities_are_distinct_across_cars_and_reconfiguration(
    hass: HomeAssistant, house_entry: MockConfigEntry
) -> None:
    first = await part(hass, house_entry, "car")
    await first.answer("user", name="First")
    await first.answer(
        "charger",
        switch="switch.first",
        plugged="binary_sensor.first",
        tracker="device_tracker.first",
        limit_entity="number.first",
    )
    assert first.result["type"] is FlowResultType.CREATE_ENTRY

    (old,) = house_entry.subentries.values()
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (house_entry.entry_id, "car"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": old.subentry_id},
    )
    edit = Walk(manager, EN["config_subentries"]["car"], result)
    await edit.answer("charger", name="Renamed")
    assert edit.result["type"] is FlowResultType.ABORT
    assert edit.result["reason"] == "reconfigure_successful"

    second = await part(hass, house_entry, "car")
    await second.answer("user", name="Second")
    await second.answer(
        "charger",
        switch="switch.first",
        plugged="binary_sensor.second",
        tracker="device_tracker.first",
        current="number.first",
    )
    assert second.errors == dict.fromkeys(
        ("switch", "tracker", "current"), "vehicle_mapping"
    )
    await second.answer(
        "charger",
        tracker="device_tracker.second",
        switch="switch.second",
        current="number.second",
        timer_start="time.second",
        timer_end="time.second",
    )
    assert second.errors == dict.fromkeys(
        ("timer_start", "timer_end"), "vehicle_mapping"
    )
    await second.answer("charger", timer_end="time.end")
    assert second.result["type"] is FlowResultType.CREATE_ENTRY


def test_explicit_action_targets_cannot_bypass_mapping_validation() -> None:
    action = {"target": {"entity_id": ["switch.charger"]}}
    cars = {
        "a": {"start_actions": [action], "stop_actions": [action]},
        "b": {"switch": "switch.charger"},
    }
    assert car_mapping_conflicts({"a": cars["a"]}) == {}
    assert "b" in car_mapping_conflicts(cars)
    assert "a" in car_mapping_conflicts(cars)


def test_device_action_targets_are_exclusive_across_cars() -> None:
    start = {
        "action": "easee.set_charger_dynamic_limit",
        "data": {"device_id": " Demo_Charger ", "current": "{{ amps }}"},
    }
    stop = {
        "action": "easee.action_command",
        "data": {"device_id": "demo_charger", "action_command": "pause"},
    }
    car = {"start_actions": [start], "stop_actions": [stop]}
    other = {"target": {"device_id": ["another", "demo_charger"]}}
    assert car_mapping_conflicts({"a": car}) == {}
    assert car_mapping_conflicts({"a": car, "b": {"stop_actions": [other]}}) == {
        "a": {"start_actions"},
        "b": {"stop_actions"},
    }


@pytest.mark.parametrize(
    "device", ["", "  ", "{{ device }}", "{% if plugged %}a{% endif %}"]
)
def test_unresolved_targets_are_not_literal_device_ids(device: str) -> None:
    action = {"data": {"device_id": device}}
    car = {"start_actions": [action]}
    assert car_mapping_conflicts({"a": car, "b": car}) == {}


def test_device_ids_have_their_own_namespace() -> None:
    action = {"data": {"device_id": "switch.charger"}}
    cars = {"a": {"start_actions": [action]}, "b": {"switch": "switch.charger"}}
    assert car_mapping_conflicts(cars) == {}
