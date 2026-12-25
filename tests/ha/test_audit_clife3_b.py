# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS stops, leaves alone or tells when it goes, or finds on its return."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import care

from .common import FLAT, House, at, part
from .test_audit_clife2_b import leave, told
from .test_cars import PLUG, TRACKER, choose

GO, HALT = "test_charger.go", "test_charger.halt"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop that is about to be seen is not waited for: the clock stands still."""
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0, raising=False)


# ------------------------------------------------------------------ lead-112


async def actions_only(hass: HomeAssistant, house: House) -> list[bool]:
    """A charger with a start and a stop action, no switch, and HECS charging there.

    While the list it gives back holds something, the charger refuses to stop.
    """
    down: list[bool] = []

    async def listen(call: ServiceCall) -> None:
        if call.service == "halt" and down:
            raise HomeAssistantError("The charger is away")
        hass.states.async_set(PLUG, "charging" if call.service == "go" else "connected")

    hass.services.async_register("test_charger", "go", listen)
    hass.services.async_register("test_charger", "halt", listen)
    house.freezer.move_to(at("2026-06-10T20:00"))
    hass.states.async_set(PLUG, "connected")
    hass.states.async_set(TRACKER, "home")
    data: dict[str, Any] = {
        "name": "Test car",
        "tracker": TRACKER,
        "plugged": PLUG,
        "start_actions": [{"action": GO}],
        "stop_actions": [{"action": HALT}],
        "max_amps": 16,
    }
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", data)])
    await house.control()
    await choose(house, "now")
    await house.minutes(2)
    assert house.sent(GO, HALT) == [(GO, {})]
    house.calls.clear()
    return down


def ten_minutes_later(hass: HomeAssistant, house: House) -> None:
    """Time passes, and the car and its charger report the same as before."""
    house.freezer.tick(600)
    for entity in (PLUG, TRACKER):
        state = hass.states.get(entity)
        assert state is not None
        hass.states.async_set(entity, state.state)


async def test_lead_112_a_charge_by_hand_after_the_stop_goes_on(
    hass: HomeAssistant, house: House
) -> None:
    """HECS stops its charge when disabled. One started by hand later is not its own."""
    await actions_only(hass, house)
    await leave(house, "disabled")
    assert house.sent(GO, HALT) == [(HALT, {})]
    ten_minutes_later(hass, house)
    await house.call(GO)  # the owner, in the app of the charger
    ten_minutes_later(hass, house)
    await leave(house, "deleted")
    assert house.sent(GO, HALT) == [(HALT, {}), (GO, {})]
    assert hass.states.is_state(PLUG, "charging")
    assert told(house) == []


async def test_lead_112_control_a_stop_that_failed_is_sent_at_the_delete(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """The charger was away when HECS was disabled, so its charge still has to stop."""
    down = await actions_only(hass, house)
    down.append(True)
    await leave(house, "disabled")
    assert hass.states.is_state(PLUG, "charging")
    assert "The charger is away" in caplog.text
    caplog.clear()
    down.clear()
    ten_minutes_later(hass, house)
    await leave(house, "deleted")
    assert house.sent(GO, HALT) == [(HALT, {}), (HALT, {})]
    assert hass.states.is_state(PLUG, "connected")
    assert told(house) == []
