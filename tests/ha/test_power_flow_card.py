# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the standalone diagram with synthetic Home Assistant registries."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

import pytest
import yaml
from homeassistant.helpers import entity_registry as er

from custom_components.hecs import dashboard

from .common import SOC, House, part
from .test_cars import CAR, LEVEL, PLUG, POWER, TRACKER


@pytest.mark.parametrize("watch", [True, False])
async def test_power_flow_card(house: House, watch: bool) -> None:
    house.hass.states.async_set(TRACKER, "home", {"latitude": 1, "longitude": 2})
    pool = {
        "name": "Pool",
        "kind": "pool",
        "entity": "switch.test_filter",
        "water_temp": "sensor.test_water",
        "power": "sensor.test_pool",
        "kw": 1.2,
    }
    air = {
        "name": "Cooling",
        "kind": "ac",
        "entity": "climate.test_air",
        "power": "sensor.test_cooling",
    }
    heater = {
        "name": "Tank",
        "kind": "hot_water",
        "entity": "switch.test_tank",
        "kw": 4,
    }
    dryer = {"name": "Dryer", "power": "sensor.test_dryer"}
    await house.start(
        {"watch_only": watch, "indoor_temp": ["sensor.test_room"]},
        [
            part("car", "a", "Test car", {**CAR, "tracker": TRACKER}),
            part(
                "car", "b", "Other", {"name": "Other", "plugged": "binary_sensor.other"}
            ),
            part("load", "pump", "Pool", pool),
            part("load", "cool", "Cooling", air),
            part("load", "tank", "Tank", heater),
            part(
                "load",
                "other",
                "Other",
                {"name": "Other", "power": "sensor.test_motor"},
            ),
            part("appliance", "dry", "Dryer", dryer),
        ],
    )
    result = await house.call("hecs.get_power_flow_card")
    assert set(result) == {"yaml"}
    card = yaml.safe_load(result["yaml"])
    assert card["type"] == "custom:hecs-power-flow"
    assert card["solar"] is True
    assert card["battery"] is True
    assert card["entities"] == {
        **{k: house.entity("sensor", k) for k in ("house_power", *dashboard.FLOW_KEYS)},
        "level": SOC,
    }
    # Duplicate names, independent keys. Neither commands nor readings in YAML.
    devices = {device["key"]: device for device in card["devices"]}
    assert len(devices) == len(card["devices"]) == 7
    assert devices["a"] == {
        "key": "a",
        "kind": "car",
        "name": "Test car",
        "status": house.entity("sensor", "a_car_status"),
        "power": POWER,
        "home_power": house.entity("sensor", "a_home_charge_power"),
        "soc": LEVEL,
        "plugged": PLUG,
        "tracker": TRACKER,
    }
    assert devices["b"] == {
        "key": "b",
        "kind": "car",
        "name": "Other",
        "status": house.entity("sensor", "b_car_status"),
        "plugged": "binary_sensor.other",
    }
    assert devices["pump"] == {
        "key": "pump",
        "kind": "pool",
        "name": "Pool",
        "status": house.entity("sensor", "pump_load_status"),
        "power": pool["power"],
        "temperature": pool["water_temp"],
    }
    assert devices["cool"] == {
        "key": "cool",
        "kind": "hvac",
        "name": "Cooling",
        "status": house.entity("sensor", "cool_load_status"),
        "power": air["power"],
        "climate": air["entity"],
        "temperature": "sensor.test_room",
    }
    assert devices["tank"] == {
        "key": "tank",
        "kind": "water",
        "name": "Tank",
        "status": house.entity("sensor", "tank_load_status"),
    }
    assert devices["other"]["kind"] == "load"
    assert devices["other"]["power"] == "sensor.test_motor"
    assert devices["dry"] == {
        "key": "dry",
        "kind": "appliance",
        "name": "Dryer",
        "status": house.entity("binary_sensor", "dry_running"),
        "power": dryer["power"],
    }
    house.hass.states.async_set(TRACKER, "away")
    assert result == await house.call("hecs.get_power_flow_card")
    assert house.sent() == []


async def test_power_flow_uses_the_current_registry(house: House) -> None:
    await house.start()
    registry = er.async_get(house.hass)
    registry.async_update_entity(
        house.entity("sensor", "house_power"), new_entity_id="sensor.test_renamed"
    )
    registry.async_update_entity(
        house.entity("sensor", "flow_battery_grid"),
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    assert card["entities"]["house_power"] == "sensor.test_renamed"
    assert "flow_battery_grid" not in card["entities"]


async def test_power_flow_grid_only(house: House) -> None:
    await house.start({"has_solar": False, "has_battery": False})
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    assert card == {
        "type": "custom:hecs-power-flow",
        "entities": {
            "house_power": house.entity("sensor", "house_power"),
            "flow_grid_house": house.entity("sensor", "flow_grid_house"),
        },
        "solar": False,
        "battery": False,
        "devices": [],
    }


@pytest.mark.parametrize(
    "rooms", [["climate.test_air"], ["sensor.test_a", "sensor.test_b"]]
)
async def test_power_flow_climate_without_a_meter(
    house: House, rooms: list[str]
) -> None:
    await house.start(
        {"indoor_temp": rooms},
        [
            part(
                "car",
                "car",
                "Car",
                {"name": "Car", "plugged": "input_boolean.test_plug"},
            ),
            part(
                "load",
                "air",
                "Air",
                {"name": "Air", "kind": "ac", "entity": "climate.test_air"},
            ),
            part(
                "load",
                "ac",
                "AC",
                {"name": "AC", "kind": "ac", "entity": "switch.test_air"},
            ),
        ],
    )
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    car, air, ac = card["devices"]
    assert set(ac) == {"key", "name", "kind", "status"}
    assert set(car) == {*ac, "plugged"}
    assert car["plugged"] == "input_boolean.test_plug"
    assert air == {
        "key": "air",
        "name": "Air",
        "kind": "hvac",
        "status": house.entity("sensor", "air_load_status"),
        "climate": "climate.test_air",
    }
    assert house.sent() == []


async def test_power_flow_assets() -> None:
    hass = Mock(config=SimpleNamespace(components=set()), data={})
    register = hass.http.async_register_static_paths = AsyncMock()
    with (
        patch.object(
            dashboard,
            "async_get_integration",
            return_value=SimpleNamespace(version="1.2.3"),
        ),
        patch.object(dashboard.frontend, "add_extra_js_url") as add,
    ):
        await dashboard.async_install(hass)
        register.assert_not_awaited()
        hass.config.components.add("frontend")
        await dashboard.async_install(hass)
        await dashboard.async_install(hass)
    register.assert_awaited_once()
    paths = register.await_args.args[0]
    assert [p.url_path for p in paths] == [
        "/hecs-assets/overview.js",
        "/hecs-assets/power-flow.js",
        "/hecs-assets/home.js",
        "/hecs-assets/navigation.js",
    ]
    assert all(
        not p.cache_headers
        and Path(p.path) == Path(dashboard.__file__).with_name(Path(p.url_path).name)
        for p in paths
    )
    assert add.call_args_list == [call(hass, f"{p.url_path}?v=1.2.3") for p in paths]
