# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a load whose switch is back late, and Charge now on a car with only a timer."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

import pytest
from homeassistant.exceptions import ServiceValidationError

from .common import TOU, House, at
from .test_audit_coord_life import OFF, ON, crash, start_again
from .test_car_timer import TIMER
from .test_care_watch_only import add_timer
from .test_cars import Charger, begin, choose
from .test_loads import PUMP, add_pump, device, pump


@pytest.mark.parametrize(
    "silent",
    [pytest.param(0, id="at_once_control"), 1, pytest.param(6, id="three_minutes")],
)
async def test_lead_137_a_run_ends_when_the_switch_is_back_late(
    house: House, hass_storage: dict[str, Any], silent: int
) -> None:
    """HECS stops the pump it started, also when the switch is silent at first."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=10)
    await house.minutes(2)
    assert house.written() == [(ON, {"entity_id": PUMP})]
    await crash(house, hass_storage)
    if silent:
        house.hass.states.async_set(PUMP, "unavailable")
    await start_again(house)  # two minutes later
    await house.tick(silent)
    assert house.written() == [(ON, {"entity_id": PUMP})]
    house.calls.clear()
    house.hass.states.async_set(PUMP, "on")  # it never stopped running
    # The run ends after 10 minutes. The pump is back after 7 at the latest.
    await house.minutes(8)
    assert house.written() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


@pytest.fixture
async def car(house: House) -> Charger:
    """A car at 50 % of 60 kWh. The home battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    await add_timer(house.hass)
    return charger


async def test_lead_167_a_car_with_only_a_timer_has_no_charge_now(
    house: House, car: Charger
) -> None:
    """HECS cannot start this car, so it offers no Charge now and books no hours."""
    await begin(house, "2026-06-10T18:00", "solar", plan=TOU, **TIMER)
    house.calls.clear()
    with suppress(ServiceValidationError):
        await choose(house, "now")
    await house.minutes(2)
    assert house.written() == []
    assert "car" not in house.hub.bookings
    assert house.state("select", "car_car_mode") == "solar"
    options = house.attributes("select", "car_car_mode")["options"]
    assert options == ["off", "solar", "cheap", "smart"]


async def test_lead_167_a_car_with_a_switch_keeps_charge_now(
    house: House, car: Charger
) -> None:
    """The same car with a charging switch is started at once, timer or not."""
    timer = {k: v for k, v in TIMER.items() if k.startswith("timer")}
    await begin(house, "2026-06-10T18:00", "solar", plan=TOU, **timer)
    await choose(house, "now")
    await house.minutes(2)
    assert car.on
    assert house.hub.bookings["car"].slots
    options = house.attributes("select", "car_car_mode")["options"]
    assert options == ["off", "solar", "cheap", "smart", "now"]
