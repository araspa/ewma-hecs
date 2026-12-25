# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who started a pump or charger after HECS had to let go of it, and who may stop it."""

from __future__ import annotations

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_cctl7_a import deaf, running, shows
from .test_audit_clife2_b import breakable
from .test_audit_coord_life import OFF, ON, disable
from .test_audit_csafe_a import delete
from .test_cars import SWITCH
from .test_loads import PUMP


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
