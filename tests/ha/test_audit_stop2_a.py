# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A stop that HECS still owes a charger, and a charge that somebody else started."""

from __future__ import annotations

import pytest
from homeassistant.core import Context
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_cctl7_a import shows
from .test_audit_coord_life import OFF
from .test_audit_ev4_a import reload
from .test_audit_ev5_a import refused_stop
from .test_cars import SWITCH

STOP = (OFF, {"entity_id": SWITCH})


def started_by(house: House, user: MockUser | None) -> None:
    """The charger goes off and on again: by a user, or by a button on the charger."""
    shows(house, SWITCH, "off")
    house.freezer.tick(5)
    context = Context(user_id=user.id) if user else None
    house.hass.states.async_set(SWITCH, "on", context=context)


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
