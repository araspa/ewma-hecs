# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who started a pump or charger after HECS had to let go of it, and who may stop it."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, ServiceCall
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_cctl7_a import deaf, running, shows
from .test_audit_clife2_b import breakable
from .test_audit_coord_life import OFF, ON, disable, start_again, stop
from .test_audit_csafe_a import delete
from .test_cars import SWITCH
from .test_loads import PUMP, device


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """HECS waits for nothing here, because the clock of a test stands still."""
    monkeypatch.setattr("custom_components.hecs.coordinator.RELEASE_PAUSE_S", 0)
    monkeypatch.setattr("custom_components.hecs.care.STOP_SHOWN_S", 0.0)


def fails(house: House, switch: str, how: str) -> list[bool]:
    """The switch refuses the order to go off, or takes it and does nothing."""
    return breakable(house) if how == "refused" else deaf(house, switch)


def answers_again(house: House, switch: str) -> None:
    """From now on the switch goes off when it is told to."""
    deaf(house, switch)[0] = False


async def by_somebody(house: House, switch: str, user: MockUser | None) -> None:
    """Off and later on again: in Home Assistant by this user, or at the device."""
    for service in (OFF, ON):
        house.freezer.tick(600)
        if user is None:
            house.hass.states.async_set(switch, service.rpartition("_")[2])
            continue
        await house.hass.services.async_call(
            *service.split("."),
            {"entity_id": switch},
            blocking=True,
            context=Context(user_id=user.id),
        )
    house.freezer.tick(600)
    house.report()
    assert house.hass.states.is_state(switch, "on")


BOTH = pytest.mark.parametrize("switch", [PUMP, SWITCH], ids=["pump", "charger"])
FAILED = pytest.mark.parametrize("how", ["refused", "ignored"])

# --------------------------------------------------------------- lead-298


@BOTH
@FAILED
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_298_a_start_after_a_failed_stop_is_not_stopped_on_deleting(
    house: House, hass_admin_user: MockUser, switch: str, how: str, in_app: bool
) -> None:
    """Whatever became of HECS's own stop, a start by somebody else is left alone."""
    await running(house, switch)
    fails(house, switch, how)
    house.calls.clear()
    await disable(house)
    assert house.sent(OFF) == [(OFF, {"entity_id": switch})]
    assert house.hass.states.is_state(switch, "on")
    answers_again(house, switch)
    await by_somebody(house, switch, hass_admin_user if in_app else None)
    house.calls.clear()
    await delete(house)
    assert house.sent() == []
    assert house.hass.states.is_state(switch, "on")


@BOTH
@FAILED
@pytest.mark.parametrize("away", [False, True], ids=["stayed_on", "dropped_out"])
async def test_lead_298_what_hecs_started_is_still_stopped_on_deleting(
    house: House, switch: str, how: str, away: bool
) -> None:
    """The stop failed and nobody touched the switch, so HECS still has to stop it."""
    await running(house, switch)
    fails(house, switch, how)
    await disable(house)
    if away:
        shows(house, switch, STATE_UNAVAILABLE, "on")
    house.freezer.tick(600)
    house.report()
    answers_again(house, switch)
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": switch})]
    assert house.hass.states.is_state(switch, "off")


# --------------------------------------------------------------- lead-306


async def enable(house: House) -> None:
    """The owner enables HECS again. The run may last 15 minutes and 5 without sun."""
    assert house.entry
    house.freezer.tick(600)
    house.report()
    house.calls.clear()
    await house.hass.config_entries.async_set_disabled_by(house.entry.entry_id, None)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(25)


@FAILED
@pytest.mark.parametrize("away", [False, True], ids=["stayed_on", "dropped_out"])
async def test_lead_306_what_hecs_started_is_stopped_after_enabling(
    house: House, how: str, away: bool
) -> None:
    """A pump that only dropped out for a moment was not started by somebody else."""
    await running(house, PUMP)
    fails(house, PUMP, how)
    await disable(house)
    if away:
        shows(house, PUMP, STATE_UNAVAILABLE, "on")
    answers_again(house, PUMP)
    await enable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


@FAILED
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_306_a_start_by_somebody_is_left_on_after_enabling(
    house: House, hass_admin_user: MockUser, how: str, in_app: bool
) -> None:
    """Off and on again while HECS was disabled: that run is not for HECS to end."""
    await running(house, PUMP)
    fails(house, PUMP, how)
    await disable(house)
    answers_again(house, PUMP)
    await by_somebody(house, PUMP, hass_admin_user if in_app else None)
    await enable(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_lead_306_a_slow_start_by_hecs_is_no_start_by_somebody(
    house: House,
) -> None:
    """HECS started the pump again, and its switch still showed off for a while.

    The stop before that worked. Then the switch takes the order to go on, tells its
    power while still off, and shows on five seconds later. HECS is loaded again, and
    still ends its own run of five hours.
    """
    await running(house, PUMP)
    await house.control(on=False)
    await house.tick()
    assert house.hass.states.is_state(PUMP, "off")

    async def accepted(_call: ServiceCall) -> None:
        """The switch takes the order. Its state follows seconds later."""

    house.hass.services.async_register("input_boolean", "turn_on", accepted)
    await house.control()
    house.calls.clear()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    if not house.sent():
        await house.tick()
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    for state in ("off", "on"):
        house.freezer.tick(5)
        house.hass.states.async_set(PUMP, state, {"power": 1.0})
    await stop(house)
    await start_again(house)
    assert house.hub.loads["pump"].control.ours
    house.calls.clear()
    await house.jump(dt_util.now() + timedelta(hours=6))
    assert house.sent() == [(OFF, {"entity_id": PUMP})]


# ------------------------------------------------ no order could be given at all


async def out_of_reach(house: House, switch: str) -> None:
    """HECS is disabled while the pump, or the plug sensor of the car, is away."""
    await running(house, switch)
    gone = PUMP if switch == PUMP else "binary_sensor.test_plug"
    before = house.hass.states.get(gone)
    assert before is not None
    house.hass.states.async_set(gone, STATE_UNAVAILABLE)
    house.calls.clear()
    await disable(house)
    assert house.sent() == []
    house.freezer.tick(60)
    house.hass.states.async_set(gone, before.state, before.attributes)


@pytest.mark.parametrize(
    ("switch", "then"),
    [
        pytest.param(PUMP, delete, id="pump_deleted"),
        pytest.param(PUMP, enable, id="pump_enabled"),
        pytest.param(SWITCH, delete, id="charger_deleted"),
    ],
)
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_298_a_start_after_a_stop_that_was_not_sent_is_left_alone(
    house: House, hass_admin_user: MockUser, switch: str, then: Any, in_app: bool
) -> None:
    """HECS could not reach it when it was disabled. A later start is not HECS's."""
    await out_of_reach(house, switch)
    await by_somebody(house, switch, hass_admin_user if in_app else None)
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(switch, "on")


@pytest.mark.parametrize(
    ("switch", "then"),
    [
        pytest.param(PUMP, delete, id="pump_deleted"),
        pytest.param(PUMP, enable, id="pump_enabled"),
        pytest.param(SWITCH, delete, id="charger_deleted"),
    ],
)
async def test_lead_298_what_was_out_of_reach_is_stopped_later(
    house: House, switch: str, then: Any
) -> None:
    """It came back still running for HECS, so HECS stops it when it can."""
    await out_of_reach(house, switch)
    house.freezer.tick(60)
    house.report()
    house.calls.clear()
    await then(house)
    assert house.sent() == [(OFF, {"entity_id": switch})]
    assert house.hass.states.is_state(switch, "off")
