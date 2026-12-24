# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Refusal and recheck paths of a battery test, a tank and a car charger."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.ev import CarCommand

from .common import FLAT, FRONIUS, GRID, HOLDING, NORMAL, House, at
from .test_cars import POWER, WAKE, Charger, begin
from .test_load_boost import add_tank, setting, tank, writes


async def test_tests_07_a_start_no_longer_allowed_does_not_even_wake_the_car(
    hass: HomeAssistant, house: House
) -> None:
    """A second try with the charger power unknown presses and writes nothing."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    charger.obeys = False  # the first try does not start the car
    await begin(house, "2026-06-10T12:00", wake=WAKE)
    vehicle = house.hub.cars["car"]
    house.calls.clear()
    vehicle.command = CarCommand(True, 16, "Queued")
    now = house.freezer().timestamp()
    await vehicle.apply(now, None)
    assert charger.said() == [("amps", 16), ("on", None)]
    # A quarter of an hour on, the power reading is gone when the next try is due.
    house.calls.clear()
    hass.states.async_set(POWER, "unavailable")
    await vehicle.apply(now + 900, None)
    assert charger.said() == []
    # With the reading back the order is written again, counting from the first try.
    hass.states.async_set(POWER, "0", {"unit_of_measurement": "W"})
    await vehicle.apply(now + 1800, None)
    assert charger.said() == [("amps", 16), ("on", None)]


async def test_tests_07_a_tank_that_refuses_extra_heat_is_only_a_warning(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused extra heat write is one plain warning, and the setting stays."""
    add_tank(hass, house)

    async def refuse(_call: ServiceCall) -> None:
        raise HomeAssistantError("No")

    hass.services.async_register("water_heater", "set_temperature", refuse)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[tank()])
    await house.control()
    await house.minutes(5)
    # The tank is at 60 and the boost is 10, so 70 was asked for.
    assert writes(house)[:1] == [70]
    assert setting(hass) == 60
    said = [r.getMessage() for r in caplog.records]
    assert [s for s in said if s.startswith("Could not change")] == [
        "Could not change the set temperature of Test tank: No"
    ]
    assert not house.hub.care.heating


async def test_tests_07_a_battery_test_ends_when_the_meters_go_away(
    hass: HomeAssistant, house: House
) -> None:
    """A running battery test cannot judge blind, so it stops and lets go."""
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.tick(2)
    await house.call("button.press", house.entity("button", "test_control"))
    await house.minutes(1)
    assert house.mode == HOLDING
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(GRID, "unavailable")

    house.report = lost  # type: ignore[method-assign]
    house.calls.clear()
    await house.minutes(3)
    sent = [(name, data["option"]) for name, data in house.sent()]
    assert sent == [("input_select.select_option", NORMAL)]
    assert house.mode == NORMAL
    # The test does not carry on when the meters come back.
    house.report = real  # type: ignore[method-assign]
    house.calls.clear()
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "unclear"
    assert house.mode == NORMAL
    assert house.sent() == []
