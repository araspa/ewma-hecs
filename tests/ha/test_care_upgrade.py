# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An upgrade from 1.5.0: nothing new acts until the owner turns it on."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.const import DOMAIN

from .common import FLAT, House, at, part
from .test_cars import CAR, Charger
from .test_load_boost import TANK, add_tank
from .test_loads import PUMP, pump

NEW = ("input_datetime.set_datetime", "time.set_value", "water_heater.set_temperature")
OLD_CAR = ("ours", "amps", "pack", "match")


async def add_car_and_pump(house: House) -> Charger:
    """A charger and a pump. Both switches share one set-up of their domain."""
    hass = house.hass
    switches = {"test_charger": {}, "test_pump": {}}
    assert await async_setup_component(
        hass, "input_boolean", {"input_boolean": switches}
    )
    charger = Charger(house)
    await charger.add()

    def drawn() -> float:
        return charger.kw() + (1.0 if hass.states.is_state(PUMP, "on") else 0.0)

    house.extra = drawn
    return charger


def old_tank() -> Any:
    data = {"name": "Test tank", "kind": "hot_water", "entity": TANK, "kw": 1.0}
    return part("load", "tank", "Test tank", data)


async def restart_as_old(
    hass: HomeAssistant,
    house: House,
    storage: dict[str, Any],
    grid: Any = None,
    **saved: Any,
) -> dict[str, Any]:
    """Unload, strip what 1.5.0 did not save, then start again."""
    assert house.entry
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    data = storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    data.pop("load_care", None)
    data["settings"].pop("car_grid", None)
    for key, car in data["cars"].items():
        data["cars"][key] = {k: v for k, v in car.items() if k in OLD_CAR}
    data.update(saved)
    if grid is not None:
        data["settings"]["car_grid"] = grid
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return data


async def test_an_old_house_behaves_as_before(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    charger = await add_car_and_pump(house)
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, 12.0, 0.5
    parts = [
        part("car", "car", "Test car", CAR),
        pump(daily_minutes=240),
        old_tank(),
    ]
    await house.start({"plan": FLAT}, parts)
    await house.control()
    await restart_as_old(hass, house, hass_storage)
    house.calls.clear()
    await house.minutes(15)
    assert charger.on  # the car still charges on sun as before
    assert hass.states.is_state(PUMP, "on"), house.state("sensor", "pump_load_status")
    assert hass.states.is_state(TANK, "eco")
    assert house.sent(*NEW) == []
    tank = hass.states.get(TANK)
    assert tank is not None
    assert tank.attributes["temperature"] == 60
    hub = house.hub
    car = hub.cars["car"]
    assert car.grid_soc == 100
    assert car.sun_share == 1.0
    assert car.learned_ready(at("2026-06-10T11:00")) is None
    assert hub.loads["pump"].control.spec.daily_minutes == 240
    assert house.state("number", "car_grid_limit") == "100.0"


async def test_damaged_new_keys_are_ignored(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    charger = Charger(house)
    await charger.add()
    house.freezer.move_to(at("2026-06-10T20:00"))
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", CAR)])
    junk = {
        "ours": False,
        "carry": [1, 2],
        "depart": {"days": {"9": "x", "1": [None, "07:00", "inf"]}},
        "limit": "held",
        "timer": {"sent_at": "soon"},
        "sessions": {"active": [1], "closed": "many", "ts": "later"},
    }
    await restart_as_old(
        hass,
        house,
        hass_storage,
        grid={"car": ["high", None]},
        cars={"car": junk},
        load_care="junk",
    )
    await house.minutes(2)
    car = house.hub.cars["car"]
    assert not car.limit.held
    assert car.sessions.current is None
    assert car.depart.days == {}
    assert car.grid_soc == 100


async def test_an_old_house_with_nothing_saved(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """A 1.5.0 entry that never saved: it starts cleanly and saves the new keys."""
    charger = await add_car_and_pump(house)
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, 12.0, 0.5
    parts = [part("car", "car", "Test car", CAR), pump(daily_minutes=240), old_tank()]
    assert not [k for k in hass_storage if k.startswith(DOMAIN)]
    await house.start({"plan": FLAT}, parts)
    await house.control()
    await house.minutes(5)
    assert charger.on
    assert house.sent(*NEW) == []
    await house.hub.async_save()
    assert house.entry
    data = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    car = data["cars"]["car"]
    assert {"carry", "depart", "limit", "timer", "sessions"} <= set(car)
    assert car["limit"]["saved"] is None
    assert set(data["load_care"]) == {"pump", "tank"}
    assert data["load_care"]["tank"]["boost"]["saved"] is None
    assert data["settings"]["car_grid"] == {"car": [100.0, 100.0]}
