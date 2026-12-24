# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Letting go: what stays HECS's own after a stop, without meters, or with no answer."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import coordinator

from .common import House
from .test_audit_coord_life import OFF, ON, disable, wrap
from .test_cars import SWITCH, Charger, begin
from .test_loads import PUMP
from .test_safety_net import running_pump


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tries of a hand back follow each other at once."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


# ----------------------------------------------------------------- lead-62


async def delete(house: House) -> None:
    """The owner deletes HECS."""
    assert house.entry
    await house.hass.config_entries.async_remove(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def enable(house: House) -> None:
    """The owner enables HECS again, and it runs for 25 minutes."""
    assert house.entry
    house.report()
    await house.hass.config_entries.async_set_disabled_by(house.entry.entry_id, None)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    # Longer than the shortest run of 15 minutes and the 5 minutes without sun.
    await house.minutes(25)
    assert house.hub.control


@pytest.mark.parametrize("then", [delete, enable])
async def test_lead_62_a_pump_started_by_hand_after_the_stop_is_left_on(
    house: House, then: Any
) -> None:
    """HECS switched its pump off when it was disabled, so a later start is not its."""
    await running_pump(house)
    house.calls.clear()
    await disable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    house.freezer.tick(600)
    await house.call(ON, PUMP)  # by the owner
    house.freezer.tick(600)
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_lead_62_a_switch_that_reports_late_is_no_different(house: House) -> None:
    """The pump went off just after the stop, and the owner switched it on later."""
    await running_pump(house)

    async def accepted(_call: ServiceCall) -> None:
        """The switch takes the order. Its state follows seconds later."""

    house.hass.services.async_register("input_boolean", "turn_off", accepted)
    house.calls.clear()
    await disable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    for seconds, state in ((5, "off"), (600, "on")):
        house.freezer.tick(seconds)
        house.hass.states.async_set(PUMP, state)
    house.calls.clear()
    await delete(house)
    assert house.sent() == []


@pytest.mark.parametrize("away", [False, True])
async def test_a_pump_that_could_not_be_stopped_is_stopped_on_deleting(
    house: House, away: bool
) -> None:
    """The pump HECS started is still on, so it is still for HECS to stop."""
    await running_pump(house)
    fails = [True]

    async def broken(_call: ServiceCall) -> None:
        if fails[0]:
            raise HomeAssistantError("not now")

    wrap(house, OFF, broken)
    await disable(house)
    assert house.hass.states.is_state(PUMP, "on")
    if away:  # and it comes back, still running
        for state in ("unavailable", "on"):
            house.freezer.tick(60)
            house.hass.states.async_set(PUMP, state)
    fails[0] = False
    house.freezer.tick(60)
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


async def test_lead_62_a_car_started_by_hand_after_the_stop_is_left_charging(
    house: House,
) -> None:
    """The same for a car: its charge after the stop is the owner's."""
    car = Charger(house)
    house.soc, house.pv = 100, 4.0
    await car.add()
    await begin(house, "2026-06-10T11:00", "solar")
    await house.minutes(8)
    assert house.hub.cars["car"].control.ours
    await disable(house)
    assert not car.on
    house.freezer.tick(600)
    await house.call(ON, SWITCH)  # by the owner
    house.freezer.tick(60)
    house.report()
    house.calls.clear()
    await delete(house)
    assert house.sent() == []
    assert car.on
