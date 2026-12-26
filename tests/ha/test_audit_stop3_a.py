# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who started a pump whose switch did not show HECS's own order to go on yet."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import ServiceCall
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_clife2_b import breakable
from .test_audit_coord_life import OFF, ON, disable
from .test_audit_csafe_a import delete
from .test_audit_stop1_a import by_somebody, enable
from .test_loads import PUMP, add_pump, device, pump


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """HECS waits for nothing here, because the clock of a test stands still."""
    monkeypatch.setattr("custom_components.hecs.coordinator.RELEASE_PAUSE_S", 0)
    monkeypatch.setattr("custom_components.hecs.care.STOP_SHOWN_S", 0.0)


THEN = pytest.mark.parametrize("then", [delete, enable], ids=["deleted", "enabled"])


async def disabled_before_it_shows(house: House) -> None:
    """HECS starts the pump and is disabled while the slow switch still shows off."""
    await add_pump(house)
    await house.start(parts=[pump()])

    async def accepted(_call: ServiceCall) -> None:
        """The switch takes the order. Its state follows seconds later."""

    house.hass.services.async_register("input_boolean", "turn_on", accepted)
    await house.control()
    house.calls.clear()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    if not house.sent():
        await house.tick()
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    house.calls.clear()
    await disable(house)
    assert house.sent() == []  # it shows off, so there is nothing to switch off yet


def works_at_once(house: House) -> None:
    """From now on the switch shows an order to go on at once."""

    async def on(_call: ServiceCall) -> None:
        house.hass.states.async_set(PUMP, "on", context=_call.context)

    house.hass.services.async_register("input_boolean", "turn_on", on)


def shows(house: House, *states: str) -> None:
    """The switch reports these states, five seconds apart. Nobody touches it."""
    for number, state in enumerate(states):
        house.freezer.tick(5)
        house.hass.states.async_set(PUMP, state, {"report": number})


@THEN
@pytest.mark.parametrize(
    "states",
    [
        pytest.param(["on"], id="at_once"),
        pytest.param(["off", "on"], id="tells_more_while_off"),
        pytest.param([STATE_UNAVAILABLE, "on"], id="away_before"),
        pytest.param([STATE_UNAVAILABLE, "off", "on"], id="away_and_off_before"),
        pytest.param(["on", STATE_UNAVAILABLE, "on"], id="away_after"),
    ],
)
async def test_lead_323_a_start_by_hecs_that_shows_late_is_stopped_by_hecs(
    house: House, then: Any, states: list[str]
) -> None:
    """HECS gave the order to go on and nobody touched the pump, so HECS stops it."""
    await disabled_before_it_shows(house)
    shows(house, *states)
    house.freezer.tick(600)
    house.report()
    house.calls.clear()
    await then(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


@THEN
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_323_a_later_start_by_somebody_is_left_alone(
    house: House, hass_admin_user: MockUser, then: Any, in_app: bool
) -> None:
    """HECS's start showed late. Then somebody pressed off and on, so it is theirs."""
    await disabled_before_it_shows(house)
    shows(house, "on")
    works_at_once(house)
    await by_somebody(house, PUMP, hass_admin_user if in_app else None)
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


@THEN
async def test_lead_323_off_and_on_soon_after_a_late_start_is_left_alone(
    house: House, then: Any
) -> None:
    """HECS's start was seen, so the off and on after that is somebody at the pump."""
    await disabled_before_it_shows(house)
    shows(house, "on", "off", "on")
    house.freezer.tick(600)
    house.report()
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


@THEN
@pytest.mark.parametrize("away", [False, True], ids=["within_reach", "was_away"])
async def test_lead_323_a_start_that_never_worked_is_not_claimed_later(
    house: House, then: Any, away: bool
) -> None:
    """After two minutes without an effect HECS's start failed. A later one is not its.

    The two minutes are the same as while HECS runs.
    """
    await disabled_before_it_shows(house)
    house.freezer.tick(600)
    if away:
        shows(house, STATE_UNAVAILABLE, "off")
        house.freezer.tick(600)
    shows(house, "on")
    house.freezer.tick(600)
    house.report()
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


@THEN
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_323_a_start_after_a_stop_just_before_disabling_is_left_alone(
    house: House, hass_admin_user: MockUser, then: Any, in_app: bool
) -> None:
    """The pump went off a moment before HECS was disabled. A later start is not HECS's."""
    await add_pump(house)
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.minutes(3)
    assert house.hass.states.is_state(PUMP, "on")
    assert house.hub.loads["pump"].control.ours
    shows(house, "off")
    house.calls.clear()
    await disable(house)
    assert house.sent() == []
    await by_somebody(house, PUMP, hass_admin_user if in_app else None)
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


@THEN
async def test_lead_323_a_restart_soon_after_a_refused_stop_is_left_alone(
    house: House, then: Any
) -> None:
    """HECS's start showed at once and its stop was refused. The next start is not its.

    All of it is over within two minutes of HECS's own start.
    """
    await add_pump(house)
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick()
    assert house.hass.states.is_state(PUMP, "on")
    down = breakable(house)
    house.calls.clear()
    await disable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    shows(house, "off", "on")
    down.clear()
    house.freezer.tick(600)
    house.report()
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_lead_323_deleting_in_one_step_stops_a_start_that_just_showed(
    house: House,
) -> None:
    """Deleted without disabling it first: what HECS started is stopped at once."""
    await add_pump(house)
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick()
    assert house.hass.states.is_state(PUMP, "on")
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
