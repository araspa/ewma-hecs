# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS writes, and does not write, when things change under its hands."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .common import House
from .test_curtail import LIMIT, limits, sunny

# ---------------------------------------------------------------- export limit


async def test_control_10_control_off_leaves_a_hand_change_alone(
    hass: HomeAssistant, house: House
) -> None:
    """A limit the owner changed is never written again when Control goes off."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    # HECS saved 5000 and set 0. The owner sets 3000, then turns Control off.
    await house.call("input_number.set_value", LIMIT, value=3000)
    await house.control(on=False)
    await house.minutes(10)
    assert limits(house) == [0.0, 3000.0]
    state = hass.states.get(LIMIT)
    assert state is not None
    assert float(state.state) == 3000


async def test_planner_02_stopping_leaves_a_hand_change_alone(
    hass: HomeAssistant, house: House
) -> None:
    """A limit the owner changed is never written when HECS stops or starts again."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    await house.call("input_number.set_value", LIMIT, value=3000)
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert limits(house) == [0.0, 3000.0]
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry.state is ConfigEntryState.LOADED
    await house.minutes(5)
    assert limits(house) == [0.0, 3000.0]
