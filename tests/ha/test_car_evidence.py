# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A cable by itself cannot tell whether a car is charging."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.core.ev import CarCommand
from custom_components.hecs.devices import Car

from .common import FLAT, House, at, part
from .test_cars import CAR, LEVEL, PLUG, SWITCH, Charger


@pytest.mark.parametrize("power_switch", [None, SWITCH])
async def test_no_start_without_evidence_of_charging_state(
    hass: HomeAssistant, power_switch: str | None
) -> None:
    """An unmetered start action cannot assume an unknown status means idle."""
    called = []

    async def write(call: ServiceCall) -> None:
        called.append(call.service)

    hass.services.async_register("test_charger", "go", write)
    vehicle = Car(
        hass,
        "car",
        {
            **CAR,
            "power": None,
            "switch": power_switch,
            "current": None,
            "start_actions": [{"action": "test_charger.go"}],
            "stop_actions": [{"action": "test_charger.halt"}],
        },
    )
    hass.states.async_set(CAR["tracker"], "home")
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(LEVEL, "45")
    hass.states.async_set(SWITCH, "unavailable")
    vehicle.read()
    assert vehicle.state.charging is None
    vehicle.command = CarCommand(True, 32, "Scheduled")
    await vehicle.apply(1000, None)
    assert not called
    assert not vehicle.state.ready
    assert not vehicle.can_start
    # A positive report that the cable is connected and the car is idle is enough.
    hass.states.async_set(PLUG, "Preparing")
    vehicle.read()
    assert vehicle.can_start
    await vehicle.apply(1200, None)
    assert called == ["go"]


@pytest.mark.parametrize(
    ("value", "restored"), [("unknown", False), ("off", True), ("error", False)]
)
async def test_unmetered_status_lost_before_a_queued_start(
    house: House, value: str, restored: bool
) -> None:
    """A confirmed cable does not authorise a write on an old switch reading."""
    charger = Charger(house)
    await charger.add()
    hass = house.hass
    vehicle = Car(hass, "car", {**CAR, "power": None})
    hass.states.async_set(CAR["tracker"], "home")
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(LEVEL, "45")
    hass.states.async_set(SWITCH, "off")
    vehicle.read()
    assert vehicle.can_start
    assert vehicle.state.charging is False
    vehicle.command = CarCommand(True, 16, "Scheduled")
    house.calls.clear()
    hass.states.async_set(SWITCH, value, {"restored": restored})
    await vehicle.apply(1000, None)
    assert not charger.said()
    assert not vehicle.can_start
    assert not vehicle.read().ready


async def test_watch_only_does_not_offer_sun_above_target(house: House) -> None:
    """A full car needs no more spare solar, even with abundant export."""
    charger = Charger(house)
    charger.soc, house.soc, house.pv, house.load = 85, 100, 8.0, 0.5
    await charger.add()
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start(
        {"plan": FLAT, "watch_only": True}, [part("car", "car", "Test car", CAR)]
    )
    await house.minutes(2)
    vehicle = house.hub.cars["car"]
    assert vehicle.state.soc is not None
    assert vehicle.state.soc >= vehicle.target_soc
    assert "target" in vehicle.command.reason.lower()
    assert not charger.said()


async def test_watch_only_respects_grid_limit_and_power_fault(house: House) -> None:
    """Preview charging on spare sun past the grid limit, unless blocked."""
    charger = Charger(house)
    charger.soc, house.soc = 65, 100
    await charger.add()
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start(
        {"plan": FLAT, "watch_only": True},
        [part("car", "car", "Test car", {**CAR, "grid_soc": 60})],
    )
    vehicle = house.hub.cars["car"]
    vehicle.mode = "cheap"
    preview = house.hub._car_watch
    assert vehicle.state.soc is not None
    assert vehicle.state.soc >= vehicle.state.grid_soc
    assert "would charge now" not in preview(vehicle, False, 0.0, True)
    assert "spare sun" in preview(vehicle, False, 5.0, True)
    vehicle.control.power_fault = True
    assert "reconnect" in preview(vehicle, False, 5.0, True)
    assert not charger.said()
