# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what a restart in the middle of the day does to panels and pumps."""

from __future__ import annotations

from typing import Any

import pytest

from .common import House, at
from .test_loads import PUMP, add_pump, pump

ON = ("input_boolean.turn_on", {"entity_id": PUMP})


async def restart(house: House, while_down: Any = None) -> None:
    """Home Assistant stops and starts again."""
    assert house.entry
    entries = house.hass.config_entries
    assert await entries.async_unload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    if while_down:
        await while_down()
    assert await entries.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def _pump_is_running_for_hecs(house: House, **options: Any) -> None:
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[pump(**options)])
    await house.control()
    await house.minutes(4)
    assert house.sent() == [ON]


@pytest.mark.parametrize("control", [True, False])
async def test_life_03_hand_start_after_downtime_is_left_on(
    house: House, control: bool
) -> None:
    """HECS never stops a pump that a person started after a power cut."""
    await _pump_is_running_for_hecs(house)

    async def power_cut() -> None:
        house.hass.states.async_set(PUMP, "off")

    await restart(house, power_cut)
    house.pv = 0.0
    await house.minutes(5)
    if not control:
        await house.control(on=False)
    house.calls.clear()
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(40)
    # The only order is the one the person gave.
    assert house.sent() == [ON]
    assert house.hass.states.is_state(PUMP, "on")


async def test_life_03_hand_start_in_watch_only_is_left_on(house: House) -> None:
    """In Watch only nothing is sent, also when HECS ran the pump before."""
    await _pump_is_running_for_hecs(house)
    assert house.entry

    async def power_cut_then_watch_only() -> None:
        house.hass.states.async_set(PUMP, "off")
        assert house.entry
        house.hass.config_entries.async_update_entry(
            house.entry, options={**house.entry.options, "watch_only": True}
        )

    await restart(house, power_cut_then_watch_only)
    await house.minutes(5)
    house.calls.clear()
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(5)
    assert house.sent() == [ON]


async def test_life_03_control_without_downtime(house: House) -> None:
    """Without a restart the same hand start is left on."""
    await _pump_is_running_for_hecs(house)
    house.hass.states.async_set(PUMP, "off")
    house.pv = 0.0
    await house.minutes(5)
    house.calls.clear()
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(40)
    assert house.sent() == [ON]
