# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A stop that HECS still owes a charger, and a charge that somebody else started."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .insight_helpers import notes
from .test_audit_cctl7_a import deaf, running, shows
from .test_audit_coord_life import OFF
from .test_audit_ctl_b import settle
from .test_audit_ev4_a import reload
from .test_audit_ev5_a import LEFT_ON, left, refused_stop
from .test_cars import AMPS, SWITCH, choose

STOP = (OFF, {"entity_id": SWITCH})


def started_by(house: House, user: MockUser | None) -> None:
    """The charger goes off and on again: by a user, or by a button on the charger."""
    shows(house, SWITCH, "off")
    house.freezer.tick(5)
    context = Context(user_id=user.id) if user else None
    house.hass.states.async_set(SWITCH, "on", context=context)


async def stopped_late(house: House) -> None:
    """HECS follows the sun, the owner picks Off, and the charger takes that order.

    The charger shows it a little later. It is still set to less than the owner's 32 A.
    """
    await running(house, SWITCH)
    deaf(house, SWITCH)
    house.calls.clear()
    await choose(house, "off")
    if not house.sent(OFF):
        await house.tick()
    assert house.sent() == [STOP]
    car = house.hub.cars["car"]
    assert car.stopping
    assert not car.control.ours
    assert car.owes_current
    house.calls.clear()


# ------------------------------------------------------------------ lead-299


@pytest.mark.parametrize("states", [(), ("unavailable", "on")], ids=["stayed", "away"])
async def test_lead_299_a_stop_still_owed_outlives_a_charger_that_was_away(
    house: House, states: tuple[str, ...]
) -> None:
    """A charger that was only away for a moment was not started by somebody else.

    It refused the stop, as it was off the network. Then a setting is changed, which
    starts HECS anew. The mode is Off, so HECS still has to end its own charge.
    """
    charger, down = await refused_stop(house)
    shows(house, SWITCH, *states)
    down.clear()
    await reload(house)
    await house.minutes(5)
    assert house.sent() == [STOP]
    assert not charger.on


@pytest.mark.parametrize("by_user", [True, False], ids=["user", "at_the_charger"])
async def test_lead_299_control_a_start_since_the_stop_is_left_after_a_reload(
    house: House, hass_admin_user: MockUser, by_user: bool
) -> None:
    """Somebody switched the charger off and on again, so that charge is theirs."""
    charger, down = await refused_stop(house)
    started_by(house, hass_admin_user if by_user else None)
    down.clear()
    await reload(house)
    await house.minutes(5)
    assert house.sent() == []
    assert charger.on


# ------------------------------------------------------------------ lead-301


@pytest.mark.parametrize("by_user", [True, False], ids=["user", "at_the_charger"])
@pytest.mark.parametrize("after", [40, 50])
async def test_lead_301_a_new_charge_is_not_stopped_as_the_car_is_deleted(
    house: House,
    hass_admin_user: MockUser,
    after: int,
    by_user: bool,
) -> None:
    """A deleted car gets its own current back only once that new charge has ended.

    HECS asks again for a stop after 45 seconds, so 40 seconds is the control case.
    """
    await stopped_late(house)
    started_by(house, hass_admin_user if by_user else None)
    sent_at = house.hub.cars["car"].sent_at
    house.freezer.move_to(dt_util.utc_from_timestamp(sent_at + after))
    house.report()
    assert house.entry
    house.hass.config_entries.async_remove_subentry(house.entry, "car")
    # Home Assistant does not wait for a task whose own time limit just ended.
    await settle(house.hass)
    await settle(house.hass)
    assert house.entry.state is ConfigEntryState.LOADED
    assert not house.hub.cars
    assert house.sent() == []
    assert house.hass.states.is_state(SWITCH, "on")
    assert notes(house.hass)[LEFT_ON] == left("Test car")


@pytest.mark.parametrize("by_user", [True, False], ids=["user", "at_the_charger"])
async def test_lead_301_a_new_charge_is_not_stopped_by_the_next_updates(
    house: House, hass_admin_user: MockUser, by_user: bool
) -> None:
    """The same start, and the car stays in HECS: that charge goes on.

    Once it has ended, the charger gets the owner's own 32 A back.
    """
    await stopped_late(house)
    started_by(house, hass_admin_user if by_user else None)
    await house.minutes(5)
    assert house.sent() == []
    assert house.hass.states.is_state(SWITCH, "on")
    assert house.hub.cars["car"].problem is None
    house.hass.states.async_set(SWITCH, "off")
    await house.minutes(3)
    assert house.sent() == [
        ("input_number.set_value", {"entity_id": AMPS, "value": 32.0})
    ]


async def test_lead_301_control_a_charger_that_was_away_is_asked_again(
    house: House,
) -> None:
    """Nobody started this charge, so HECS asks twice more and then says so."""
    await stopped_late(house)
    shows(house, SWITCH, "unavailable", "on")
    await house.minutes(5)
    assert house.sent() == [STOP, STOP]
    assert house.hub.cars["car"].problem
