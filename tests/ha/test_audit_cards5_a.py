# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the plan card reads from Home Assistant (batch cards5_a)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, State

from .common import House


async def test_lead_162_a_new_token_is_no_new_picture(
    hass: HomeAssistant, house: House
) -> None:
    """The state of the picture is the time of its plan, and a new token leaves it.

    dev/overview_check.py gives its picture this shape. HECS stops here, and
    Home Assistant goes on renewing the token every five minutes.
    """
    await house.start()

    def picture() -> State:
        state = hass.states.get(house.entity("image", "plan"))
        assert state
        return state

    before = picture()
    entity = hass.data["image"].get_entity(before.entity_id)
    house.freezer.tick(300)
    entity.async_update_token()
    entity.async_write_ha_state()
    after = picture()
    assert after.state == before.state
    assert (after.last_updated - before.last_updated).total_seconds() == 300
    # A new plan moves the time.
    await house.minutes(6)
    assert picture().state > before.state
