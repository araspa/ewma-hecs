# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a load that a person switches while HECS is away for a restart."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from .common import House, at
from .test_loads import CLIMATE, INDOOR, PUMP, add_pump, air, pump, sunny

ON = ("input_boolean.turn_on", {"entity_id": PUMP})


async def _restart(house: House, meanwhile: Callable[[], Awaitable[None]]) -> None:
    """HECS stops, something happens, and HECS starts again."""
    assert house.entry
    entries = house.hass.config_entries
    assert await entries.async_unload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await meanwhile()
    assert await entries.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def _pump_runs_for_hecs(house: House) -> None:
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(4)
    assert house.sent() == [ON]


async def _nothing() -> None:
    """Nobody touches anything."""


@pytest.mark.parametrize("watch_only", [True, False])
async def test_control_03_hand_start_long_after_a_restart_is_left_on(
    house: House, watch_only: bool
) -> None:
    """A pump that was off after a restart is not stopped once a person starts it."""
    await _pump_runs_for_hecs(house)

    async def relay_drops() -> None:
        house.hass.states.async_set(PUMP, "off")

    await _restart(house, relay_drops)
    house.pv = 0.0
    await house.minutes(5)
    assert house.entry
    if watch_only:
        house.hass.config_entries.async_update_entry(
            house.entry, options={**house.entry.options, "watch_only": True}
        )
        await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(60)
    house.calls.clear()
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(40)
    # The only order is the one the person gave.
    assert house.sent() == [ON]
    assert house.hass.states.is_state(PUMP, "on")


@pytest.mark.parametrize("restart", [True, False])
async def test_tests_01_a_pump_stopped_by_hand_stays_off(
    house: House, restart: bool
) -> None:
    """A pump that a person stops stays off that day, also during a restart."""
    await _pump_runs_for_hecs(house)

    async def by_hand() -> None:
        await house.call("input_boolean.turn_off", PUMP)
        house.calls.clear()

    if restart:
        await _restart(house, by_hand)
    else:
        await by_hand()
    await house.minutes(60)  # 2.5 kW to spare all the time
    assert house.sent() == []
    assert (
        house.state("sensor", "pump_load_status")
        == "Switched off by hand, so leaving it off today"
    )


async def test_tests_01_control_a_pump_nobody_stopped_runs_on(house: House) -> None:
    """A pump that is still on after a restart runs on, and HECS stops it later."""
    await _pump_runs_for_hecs(house)
    house.calls.clear()
    await _restart(house, _nothing)
    await house.minutes(20)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")
    house.pv = 0.0
    await house.minutes(20)
    assert house.sent() == [("input_boolean.turn_off", {"entity_id": PUMP})]


@pytest.mark.parametrize("by_hand", [True, False])
async def test_tests_01_air_con_stopped_by_hand_stays_off(
    house: House, sky: Any, by_hand: bool
) -> None:
    """Air conditioning that a person stops during a restart stays off that day."""
    unit = await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "28", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.mode == "cool"

    async def stop() -> None:
        unit.mode = "off"
        unit.show()

    await _restart(house, stop if by_hand else _nothing)
    unit.calls.clear()
    await house.minutes(30)
    assert unit.calls == []
    assert house.hass.states.is_state(CLIMATE, "off" if by_hand else "cool")
