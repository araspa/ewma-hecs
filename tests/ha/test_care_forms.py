# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The car and load forms: grid limit, part sun, leaving, limit, timer, boost, pool."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN

from .common import BASE
from .test_config_flow import EN, part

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
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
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
