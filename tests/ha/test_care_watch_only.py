# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Watch only: the car and load helpers write nothing to the house."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import TOU, House, at, part
from .test_car_limit import LIMIT, LimitCharger, target, writes
from .test_cars import CAR, begin, choose
from .test_load_boost import add_tank, tank

START = "input_datetime.test_timer_start"
END = "input_datetime.test_timer_end"
WRITES = (
    "input_number.set_value",
    "number.set_value",
    "input_datetime.set_datetime",
    "time.set_value",
    "water_heater.set_temperature",
    "water_heater.turn_on",
    "water_heater.turn_off",
    "climate.set_temperature",
    "input_boolean.turn_on",
    "input_boolean.turn_off",
    "input_button.press",
)


async def add_timer(hass: HomeAssistant) -> None:
    """A car's own timer, as two time helpers."""
    clock = {"has_time": True, "has_date": False, "initial": "22:00"}
    assert await async_setup_component(
        hass,
        "input_datetime",
        {"input_datetime": {"test_timer_start": clock, "test_timer_end": clock}},
    )
    await hass.async_block_till_done(wait_background_tasks=True)


def parts() -> list[Any]:
    """A car with its own limit, a car with its own timer, and a hot water tank."""
    timer = {
        **CAR,
        "name": "Timer car",
        "tracker": "device_tracker.timer_car",
        "plugged": "binary_sensor.timer_car",
        "soc": "sensor.timer_car_soc",
        "power": "sensor.timer_car_power",
        "switch": "",
        "current": "",
        "timer_start": START,
        "timer_end": END,
    }
    return [
        part("car", "car", "Test car", {**CAR, "limit_entity": LIMIT}),
        part("car", "timer", "Timer car", timer),
        tank(),
    ]


async def test_watch_only_writes_nothing(hass: HomeAssistant, house: House) -> None:
    charger = LimitCharger(house)
    await charger.add()
    await add_timer(hass)
    add_tank(hass, house)
    house.extra = charger.kw
    house.freezer.move_to(at("2026-06-10T11:00"))
    charger.soc = 60
    house.soc, house.pv, house.load = 100, 8.0, 0.5
    hass.states.async_set("device_tracker.timer_car", "home")
    hass.states.async_set("binary_sensor.timer_car", "on")
    hass.states.async_set("sensor.timer_car_soc", "60", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.timer_car_power", "0", {"unit_of_measurement": "W"})
    await house.start({"plan": TOU, "watch_only": True}, parts())
    await target(house, 92)
    await choose(house, "now")
    await house.call(
        "select.select_option",
        house.entity("select", "timer_car_mode"),
        option="smart",
    )
    house.calls.clear()
    await house.minutes(40)
    assert house.sent(*WRITES) == []
    assert house.written() == []  # any action at all, such as a plain switch
    assert not house.hub.cars["car"].limit.held
    assert not house.hub.loads["tank"].boosted.held


async def test_watch_only_puts_back_only_what_hecs_raised(
    hass: HomeAssistant, house: House
) -> None:
    """Raised before Watch only was turned on: that one value goes back."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert writes(house) == [95.0]
    entry = house.entry
    assert entry
    house.calls.clear()
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "watch_only": True}
    )
    await hass.async_block_till_done(wait_background_tasks=True)  # HECS reloads
    assert house.hub.watch_only
    await house.minutes(10)
    assert writes(house) == [80.0]
    assert house.sent("input_boolean.turn_on", "input_button.press") == []
    # HECS had also started this charge, so it stops it and resets the current.
    assert house.written() == [
        ("input_boolean.turn_off", {"entity_id": CAR["switch"]}),
        ("input_number.set_value", {"entity_id": LIMIT, "value": 80.0}),
        ("input_number.set_value", {"entity_id": CAR["current"], "value": 32.0}),
    ]
