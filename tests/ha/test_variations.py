# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Every kind of house gets what it has, and nothing it does not have."""

from __future__ import annotations

import re
from typing import Any

import pytest
import yaml
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.hecs import detect
from custom_components.hecs.core.health import LEARN_DAYS, WATCH_DAYS

from .common import FLAT, FRONIUS, House, at, hours, part
from .test_cars import CAR
from .test_services import remember

METER = "sensor.test_pump_power"
AIR_METER = "sensor.test_air_power"
INDOOR = "sensor.test_indoor"
WATTS = {"unit_of_measurement": "W", "device_class": "power"}

SOLAR_FLOWS = {"flow_solar_house", "flow_solar_grid"}
BATTERY_FLOWS = {"flow_battery_house", "flow_battery_grid", "flow_grid_battery"}
BOTH_FLOWS = {"flow_solar_battery"}
ALWAYS = {"flow_grid_house", "stage", "why", "health", "price"}
BATTERY_ONLY = {"battery_spare", "battery_action", "runs_low_at"}

NO_SOLAR = {"has_solar": False, "solar_power": [], "arrays": []}
NO_BATTERY = {"has_battery": False, "battery_power": [], "battery_soc": None}

POOL = part(
    "load",
    "pump",
    "Pump",
    {"name": "Pump", "kind": "pool", "entity": "switch.test_pump", "kw": 1.0},
)
POOL_METER = part(
    "load", "pump", "Pump", {"name": "Pump", "kind": "pool", "power": METER, "kw": 1.0}
)
COMFORT = {"cool_to": 22, "too_hot": 26, "heat_to": 21, "too_cold": 18}
AIR_METER_ONLY = part(
    "load",
    "air",
    "Air",
    {"name": "Air", "kind": "ac", "power": AIR_METER, "kw": 2.0, **COMFORT},
)
A_CAR = part("car", "car", "Test car", CAR)

# name: (options, parts, needs an inverter, solar, battery, control of the battery)
HOUSES: dict[str, tuple[dict[str, Any], list[Any], bool, bool, bool, bool]] = {
    "solar_battery_control": (FRONIUS, [POOL, A_CAR], True, True, True, True),
    "solar_battery_watching": ({}, [], False, True, True, False),
    "solar_only": (NO_BATTERY, [POOL], False, True, False, False),
    "battery_only": ({**NO_SOLAR, **FRONIUS}, [], True, False, True, True),
    "battery_only_watching": (NO_SOLAR, [A_CAR], False, False, True, False),
    "grid_only": ({**NO_SOLAR, **NO_BATTERY}, [], False, False, False, False),
    "grid_only_flat_price": (
        {**NO_SOLAR, **NO_BATTERY, "plan": FLAT},
        [A_CAR],
        False,
        False,
        False,
        False,
    ),
    "flat_price": ({"plan": FLAT}, [POOL], False, True, True, False),
    "meters_only_loads": ({}, [POOL_METER, AIR_METER_ONLY], False, True, True, False),
    "solar_only_meter_pool": (NO_BATTERY, [POOL_METER], False, True, False, False),
}


def ours(hass: HomeAssistant, house: House) -> dict[str, str]:
    """Key to entity id, for everything HECS made."""
    assert house.entry
    start = len(house.entry.entry_id) + 1
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, house.entry.entry_id)
    return {e.unique_id[start:]: e.entity_id for e in entries}


def entities_in(card: Any) -> set[str]:
    """Every entity a card shows or reads in a template."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("entity"), str):
                found.add(node["entity"])
            if isinstance(node.get("content"), str):
                found.update(
                    re.findall(
                        r"'((?:sensor|binary_sensor|switch)\.\w+)'", node["content"]
                    )
                )
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(card)
    return found


@pytest.mark.parametrize("name", list(HOUSES))
async def test_each_house_gets_only_what_it_has(
    hass: HomeAssistant, house: House, name: str
) -> None:
    options, parts, inverter, solar, battery, control = HOUSES[name]
    if inverter:
        await house.add_inverter()
    hass.states.async_set(METER, "0", WATTS)
    hass.states.async_set(AIR_METER, "0", WATTS)
    await house.start(options, parts)
    await house.jump(at("2026-06-10T09:00"))
    await house.minutes(3)
    made = ours(hass, house)
    keys = set(made)

    assert ALWAYS <= keys
    assert (SOLAR_FLOWS <= keys) is solar
    assert not (SOLAR_FLOWS & keys) or solar
    assert (BATTERY_FLOWS | BATTERY_ONLY <= keys) is battery
    assert not ((BATTERY_FLOWS | BATTERY_ONLY) & keys) or battery
    assert (BOTH_FLOWS <= keys) is (solar and battery)
    assert ("charge_battery" in keys) is control
    assert ("grid_charging" in keys) is battery  # advice plans use it too
    assert ("solar_today" in keys) is solar

    # The plan is worked out and says why, whatever the house has.
    assert house.state("sensor", "why") not in ("unknown", "unavailable", "")
    assert len(house.hub.data.plan.slots) >= 48
    assert house.state("sensor", "stage") == "learning"
    assert house.state("binary_sensor", "problem") == "off"

    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        answer = await house.call(action)
        assert answer
        shown = entities_in(yaml.safe_load(answer["yaml"]))
        assert len(shown) >= 6, action
        assert shown <= set(made.values()), (action, shown - set(made.values()))
        assert (made["flow_grid_house"] in shown) is True
        assert any(made[k] in shown for k in BATTERY_FLOWS & keys) is battery

    # Turning control on must never break a house, whatever it lacks.
    await house.control()
    await house.minutes(3)
    assert house.state("sensor", "stage") == "control"
    assert house.state("sensor", "why") not in ("unknown", "unavailable", "")


async def test_flows_add_up_to_the_meters(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.pv, house.load, house.soc = 4.0, 1.0, 50
    await house.start()
    await house.minutes(2)

    def kw(key: str) -> float:
        return float(house.state("sensor", key))

    # 4 kW of sun: 1 to the house, 3 to the battery, nothing bought or sold.
    assert kw("flow_solar_house") == pytest.approx(1.0, abs=0.05)
    assert kw("flow_solar_battery") == pytest.approx(3.0, abs=0.05)
    assert kw("flow_solar_grid") == pytest.approx(0.0, abs=0.05)
    assert kw("flow_grid_house") == pytest.approx(0.0, abs=0.05)
    house.pv, house.load = 0.0, 2.0
    await house.minutes(2)
    assert kw("flow_battery_house") == pytest.approx(2.0, abs=0.05)
    assert kw("flow_solar_house") == 0


async def test_learning_mode_then_ready_then_control(house: House) -> None:
    await house.start()
    await house.minutes(2)
    assert house.state("sensor", "stage") == "learning"
    first = house.attributes("sensor", "stage")
    assert first["days_to_go"] == LEARN_DAYS
    assert first["days_needed"] == LEARN_DAYS
    assert first["days_watching_needed"] == WATCH_DAYS
    assert first["would_do_now"]

    # A week of this house's own days, and three days of watching it.
    hub = house.hub
    remember(house, LEARN_DAYS + 3)
    for back in range(LEARN_DAYS + 2, 0, -1):
        day = (house.freezer() - hours(24 * back)).date()
        rows = [r for r in hub.ledger.rows.values() if at_day(r.ts) == day]
        hub.learn_day(day, rows)
    assert hub.load_model.days_learned >= LEARN_DAYS
    await house.minutes(2)
    assert house.state("sensor", "stage") == "learning"
    assert house.attributes("sensor", "stage")["days_to_go"] == WATCH_DAYS
    assert hub.since is not None
    hub.since -= WATCH_DAYS * 86400
    await house.minutes(2)
    assert house.state("sensor", "stage") == "ready"
    assert house.attributes("sensor", "stage")["days_to_go"] == 0

    await house.control()
    await house.minutes(2)
    assert house.state("sensor", "stage") == "control"
    await house.control(False)
    await house.minutes(2)
    assert house.state("sensor", "stage") == "ready"


def at_day(ts: float) -> Any:
    """The local day an hour belongs to."""
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date()


async def test_the_first_day_is_remembered_over_a_restart(
    hass: HomeAssistant, house: House
) -> None:
    entry = await house.start()
    await house.minutes(2)
    since = house.hub.since
    assert since is not None
    await house.tick(count=2, seconds=3600)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert house.hub.since == since


async def test_a_pool_pump_with_only_a_meter(hass: HomeAssistant, house: House) -> None:
    """It is watched and timed, and never switched: there is nothing to switch."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 0.3
    hass.states.async_set(METER, "0", WATTS)
    await house.start(parts=[POOL_METER])
    await house.control()
    await house.minutes(3)
    keys = set(ours(hass, house))
    assert {"pump_load_status", "pump_minutes_today"} <= keys
    assert not {"pump_load_mode", "pump_run_now", "pump_next_start"} & keys
    assert house.state("sensor", "pump_load_status").startswith("Off.")

    house.pv = 4.0
    await house.minutes(3)
    assert house.state("sensor", "pump_load_status") == (
        "There is enough spare solar power to run it now"
    )
    hass.states.async_set(METER, "950", WATTS)
    house.extra = lambda: 0.95
    await house.minutes(10)
    assert house.state("sensor", "pump_load_status") == "Running, 0.9 kW" or (
        house.state("sensor", "pump_load_status") == "Running, 1.0 kW"
    )
    assert 8 <= float(house.state("sensor", "pump_minutes_today")) <= 11
    hass.states.async_set(METER, "unavailable")
    await house.minutes(2)
    assert house.state("sensor", "pump_load_status") == (
        "No reading from its power sensor"
    )
    assert house.sent() == []
    with pytest.raises(HomeAssistantError, match="only watch"):
        await house.hub.async_run_load("pump", 10)


async def test_air_con_with_only_a_meter_gets_advice(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A hot house on a hot day with spare sun: worth switching on, by hand."""
    sky.warm = 34.0
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.pv, house.soc = 6.0, 100
    hass.states.async_set(AIR_METER, "0", WATTS)
    hass.states.async_set(INDOOR, "28", {"unit_of_measurement": "°C"})
    heard: list[ServiceCall] = []
    for name in ("set_hvac_mode", "set_temperature", "turn_on"):
        hass.services.async_register("climate", name, heard.append)
    await house.start({"indoor_temp": [INDOOR]}, [AIR_METER_ONLY])
    await house.control()
    await house.minutes(5)
    keys = set(ours(hass, house))
    assert "air_comfort_advice" in keys
    assert not {"air_load_mode", "air_run_now"} & keys
    assert house.attributes("sensor", "air_comfort_advice")["action"] == "run"
    assert house.state("sensor", "air_load_status").startswith("Worth switching on")
    assert heard == []
    assert house.sent() == []


async def test_a_weather_service_that_only_gives_words(
    hass: HomeAssistant, house: House
) -> None:
    """The Bureau of Meteorology says 'sunny' or 'cloudy', with no cloud number."""
    word = "sunny"

    async def forecasts(_call: ServiceCall) -> dict[str, Any]:
        start = at("2026-06-10T01:00")
        return {
            "weather.test": {
                "forecast": [
                    {
                        "datetime": (start + hours(i)).isoformat(),
                        "temperature": 25,
                        "condition": word,
                    }
                    for i in range(48)
                ]
            }
        }

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )
    await house.start({"open_meteo": False, "weather": "weather.test"})
    noon = at("2026-06-11T12:10").timestamp()
    clear = house.hub.forecasts.outlook(noon)
    assert clear
    word = "pouring"
    await house.jump(at("2026-06-10T02:05"))
    await house.minutes(6)
    wet = house.hub.forecasts.outlook(noon)
    assert wet
    # 5% of the sky covered against 95%.
    assert wet[1] == pytest.approx(clear[1] * 0.335 / 0.965, rel=0.02)


async def test_the_weather_entity_stands_in_when_open_meteo_is_down(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    async def forecasts(_call: ServiceCall) -> dict[str, Any]:
        start = at("2026-06-10T01:00")
        return {
            "weather.test": {
                "forecast": [
                    {
                        "datetime": (start + hours(i)).isoformat(),
                        "temperature": 41,
                        "condition": "sunny",
                    }
                    for i in range(48)
                ]
            }
        }

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )
    sky.status = 500
    await house.start({"weather": "weather.test"})
    outlook = house.hub.forecasts.outlook(at("2026-06-11T12:10").timestamp())
    assert outlook
    assert outlook[0] == 41


async def test_australia_is_pointed_at_its_weather_bureau(hass: HomeAssistant) -> None:
    await hass.config.async_update(country="AU")
    text = detect.checklist(hass, solar=True, prefs={})
    assert "Bureau of Meteorology" in text
    assert "repository=bureau_of_meteorology" in text
    hass.config.components.add("bureau_of_meteorology")
    assert "Bureau of Meteorology" in detect.checklist(hass, solar=True, prefs={})
    await hass.config.async_update(country="DE")
    text = detect.checklist(hass, solar=True, prefs={})
    assert "Bureau of Meteorology" not in text
    assert "A weather forecast" in text
