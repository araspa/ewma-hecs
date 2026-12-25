# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A load is deleted or gets another switch while HECS is disabled."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockUser
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from .common import House
from .insight_helpers import notes
from .test_audit_cctl7_a import deaf, running, shows
from .test_audit_coord_life import OFF, disable
from .test_audit_ctl_b import LEFT_ON, OTHER
from .test_audit_flow2_b import _change
from .test_audit_stop1_a import (  # noqa: F401
    _no_pauses,
    answers_again,
    by_somebody,
    enable,
    fails,
    out_of_reach,
)
from .test_home import request
from .test_loads import PUMP


async def disabled(house: House, how: str) -> None:
    """HECS runs the pump and is disabled, and its stop does not reach the pump."""
    if how == "out_of_reach":
        await out_of_reach(house, PUMP)
        deaf(house, PUMP)
    else:
        await running(house, PUMP)
        fails(house, PUMP, how)
        house.calls.clear()
        await disable(house)
        assert house.sent() == [(OFF, {"entity_id": PUMP})]
    answers_again(house, PUMP)
    assert house.hass.states.is_state(PUMP, "on")


async def take_away(house: House, change: str, ws: WebSocketGenerator) -> None:
    """What the owner does on the page of HECS in Home Assistant, while it is off."""
    entry = house.entry
    assert entry
    assert entry.disabled_by
    if change == "deleted":
        assert await async_setup_component(house.hass, "config", {})
        reply = await request(
            await ws(house.hass),
            type="config_entries/subentries/delete",
            entry_id=entry.entry_id,
            subentry_id="pump",
        )
        assert reply["success"], reply
        assert "pump" not in entry.subentries
    else:
        walk = await _change(house.hass, entry, "load", "pump")
        await walk.answer("details", entity=OTHER)
        assert walk.result["type"] is FlowResultType.ABORT
        assert walk.result["reason"] == "reconfigure_successful"
        assert entry.subentries["pump"].data["entity"] == OTHER
    assert entry.state is ConfigEntryState.NOT_LOADED


HOW = pytest.mark.parametrize("how", ["refused", "ignored", "out_of_reach"])
CHANGE = pytest.mark.parametrize("change", ["deleted", "another_plug"])


# --------------------------------------------------------------- lead-318


@HOW
@CHANGE
@pytest.mark.parametrize("in_app", [True, False], ids=["by_user", "at_the_device"])
async def test_lead_318_a_later_start_on_an_old_switch_is_left_on(
    house: House,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: MockUser,
    how: str,
    change: str,
    in_app: bool,
) -> None:
    """Off and on again since HECS let go: that run is not for HECS to end."""
    await disabled(house, how)
    await take_away(house, change, hass_ws_client)
    await by_somebody(house, PUMP, hass_admin_user if in_app else None)
    await enable(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")
    assert LEFT_ON not in notes(house.hass)


@HOW
@CHANGE
@pytest.mark.parametrize("away", [False, True], ids=["stayed_on", "dropped_out"])
async def test_lead_318_what_hecs_left_on_is_still_switched_off(
    house: House,
    hass_ws_client: WebSocketGenerator,
    how: str,
    change: str,
    away: bool,
) -> None:
    """Nobody touched the old switch, so HECS ends its own run there, one time."""
    await disabled(house, how)
    await take_away(house, change, hass_ws_client)
    if away:
        shows(house, PUMP, STATE_UNAVAILABLE, "on")
    await enable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    assert LEFT_ON not in notes(house.hass)
