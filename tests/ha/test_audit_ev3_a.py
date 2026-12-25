# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whose run it is after a stop, a dropout, a restart or a passing limit."""

from __future__ import annotations

import pytest
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_clife_a import edit, enable
from .test_audit_coord_life import start_again, stop
from .test_audit_ctl3_b import STOPPED, delete, running
from .test_audit_ctl_b import OTHER
from .test_loads import PUMP

# --------------------------------------------------------------------- lead-132


def let_go(house: House, change: str) -> None:
    """The owner gives the pump another plug, or deletes it."""
    if change == "deleted":
        delete(house)
    else:
        edit(house, "pump", entity=OTHER)


async def off_and_on(house: House, user: MockUser | None) -> None:
    """The old plug goes off, and a minute later on again."""
    for action in ("turn_off", "turn_on"):
        house.freezer.tick(60)
        await house.hass.services.async_call(
            "input_boolean",
            action,
            {"entity_id": PUMP},
            blocking=True,
            context=Context(user_id=user.id if user else None),
        )


@pytest.mark.parametrize("change", ["another_plug", "deleted"])
async def test_lead_132_an_old_switch_that_a_person_turned_on_is_left(
    hass: HomeAssistant, house: House, hass_admin_user: MockUser, change: str
) -> None:
    """HECS does not turn off an old switch that a person turned on after its stop."""
    await running(house)
    await stop(house)
    let_go(house, change)
    await off_and_on(house, hass_admin_user)
    house.calls.clear()
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == []
    assert hass.states.is_state(PUMP, "on")


async def test_lead_132_a_start_after_our_own_stop_is_left(
    hass: HomeAssistant, house: House
) -> None:
    """Disabled, HECS turned the switch off itself, so a later start is not its own.

    A button on the plug itself has no user, as here.
    """
    await running(house)
    await enable(house, False)
    assert house.sent() == [STOPPED]
    let_go(house, "another_plug")
    house.freezer.tick(60)
    hass.states.async_set(PUMP, "on")
    house.calls.clear()
    house.report()
    await enable(house, True)
    await house.minutes(25)
    assert house.sent() == []
    assert hass.states.is_state(PUMP, "on")


@pytest.mark.parametrize("change", ["another_plug", "deleted"])
async def test_lead_132_a_switch_that_only_dropped_out_is_still_ours(
    hass: HomeAssistant, house: House, change: str
) -> None:
    """Control: a new time of change without a person is no start by a person."""
    await running(house)
    await stop(house)
    let_go(house, change)
    for state in ("unavailable", "on"):
        house.freezer.tick(60)
        hass.states.async_set(PUMP, state)
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == [STOPPED]
    assert hass.states.is_state(PUMP, "off")
