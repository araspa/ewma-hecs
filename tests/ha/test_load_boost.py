# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Extra heat on spare sun: a tank set hotter while it runs on sun, then put back."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall

from .common import House, at, part

TANK = "water_heater.test_tank"


def tank(**data: Any) -> Any:
    """A hot water tank behind a water heater entity."""
    return part(
        "load",
        "tank",
        "Test tank",
        {
            "name": "Test tank",
            "kind": "hot_water",
            "entity": TANK,
            "kw": 1.0,
            "boost": 10,
            **data,
        },
    )


def add_tank(hass: HomeAssistant, house: House, setting: float = 60) -> None:
    """A pretend water heater that does what it is told."""
    attrs = {"temperature": setting, "min_temp": 40, "max_temp": 80}
    hass.states.async_set(TANK, "off", attrs)

    def change(state: str | None = None, **more: Any) -> None:
        old = hass.states.get(TANK)
        assert old is not None
        hass.states.async_set(
            TANK, state or old.state, {**old.attributes, **more}, force_update=True
        )

    async def turn_on(_call: ServiceCall) -> None:
        change("eco")

    async def turn_off(_call: ServiceCall) -> None:
        change("off")

    async def set_temperature(call: ServiceCall) -> None:
        change(temperature=call.data["temperature"])

    hass.services.async_register("water_heater", "turn_on", turn_on)
    hass.services.async_register("water_heater", "turn_off", turn_off)
    hass.services.async_register("water_heater", "set_temperature", set_temperature)
    house.extra = lambda: 1.0 if hass.states.is_state(TANK, "eco") else 0.0


def setting(hass: HomeAssistant) -> float:
    state = hass.states.get(TANK)
    assert state is not None
    return float(state.attributes["temperature"])


def writes(house: House) -> list[float]:
    return [
        d["temperature"] for n, d in house.calls if n == "water_heater.set_temperature"
    ]


async def sunny(hass: HomeAssistant, house: House, **data: Any) -> None:
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[tank(**data)])


async def test_hotter_on_sun_then_put_back(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert hass.states.is_state(TANK, "eco")
    assert setting(hass) == 70
    house.pv = 0.0
    await house.minutes(25)
    assert hass.states.is_state(TANK, "off")
    assert setting(hass) == 60
    assert writes(house) == [70, 60]


async def test_capped_for_hot_water(hass: HomeAssistant, house: House) -> None:
    add_tank(hass, house, setting=70)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[tank(boost=15)])
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 75  # never past 75 °C, though the tank allows 80


async def test_watch_only_never_boosts(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.minutes(10)
    assert writes(house) == []


async def test_watch_only_still_puts_back(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 70
    await house.control(False)
    await house.minutes(2)
    assert setting(hass) == 60


async def test_put_back_after_a_restart(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 70
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    house.pv = 0.0
    await house.minutes(25)
    assert setting(hass) == 60


async def test_a_change_by_hand_wins(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    await house.call("water_heater.set_temperature", TANK, temperature=55)
    await house.minutes(5)
    house.pv = 0.0
    await house.minutes(25)
    assert setting(hass) == 55


async def test_an_unknown_setting_is_never_written(
    hass: HomeAssistant, house: House
) -> None:
    await sunny(hass, house)
    hass.states.async_set(TANK, "off", {"max_temp": 80})
    await house.control()
    await house.minutes(5)
    assert writes(house) == []


async def test_no_boost_set_writes_nothing(hass: HomeAssistant, house: House) -> None:
    """A tank set up before this option is only switched, as before."""
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    data = {"name": "Test tank", "kind": "hot_water", "entity": TANK, "kw": 1.0}
    await house.start(parts=[part("load", "tank", "Test tank", data)])
    await house.control()
    await house.minutes(5)
    assert hass.states.is_state(TANK, "eco")
    assert writes(house) == []
