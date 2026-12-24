# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still knows, and still does, across a stop, an error or a restart."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from .common import TOU, House, at
from .insight_helpers import restart_with, saved_day
from .test_loads import PUMP, add_pump, device, pump, set_mode

ON, OFF = "input_boolean.turn_on", "input_boolean.turn_off"


async def stop(house: House) -> None:
    """Home Assistant shuts down in the normal way."""
    assert house.entry
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)


async def start_again(house: House, when: str | None = None) -> None:
    """Home Assistant comes back, at `when` or two minutes later."""
    assert house.entry
    if when:
        house.freezer.move_to(at(when))
    else:
        house.freezer.tick(120)
    house.report()
    assert await house.hass.config_entries.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


# ------------------------------------------------------------------ life-01


@pytest.mark.parametrize(
    "back",
    [
        pytest.param("2026-06-10T23:50:00", id="same_day_control"),
        pytest.param("2026-06-11T00:05:00", id="over_midnight"),
    ],
)
async def test_life_01_a_timed_run_ends_after_a_restart(
    house: House, back: str
) -> None:
    """A run somebody asked for ends on time, also when a restart spans midnight."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T23:30:10"))
    await house.start(parts=[pump()])
    await house.control()
    # 23:30 plus 60 minutes: the pump has to stop at about 00:30.
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(10)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await stop(house)
    await start_again(house, back)
    house.calls.clear()
    await house.jump(at("2026-06-11T00:20:00"))
    assert house.hass.states.is_state(PUMP, "on")
    assert house.sent() == []
    await house.minutes(15)  # 00:35
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


@pytest.mark.parametrize(
    "back",
    [
        pytest.param("2026-06-10T23:50:00", id="same_day_control"),
        pytest.param("2026-06-11T00:05:00", id="over_midnight"),
    ],
)
async def test_life_01_a_cheap_run_ends_after_a_restart(
    house: House, back: str
) -> None:
    """A run HECS started on cheap power ends with it, also over midnight."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T23:30:10"))
    house.battery = 0.0  # there is no battery, so the pump runs from the grid
    night = {**TOU["windows"][0], "start": "22:00", "end": "06:00"}
    plan = {**TOU, "windows": [night, TOU["windows"][1]]}
    await house.start(
        {"plan": plan, "has_solar": False, "has_battery": False}, [pump()]
    )
    await house.control()
    await set_mode(house, "cheap")
    await house.minutes(10)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await stop(house)
    await start_again(house, back)
    house.calls.clear()
    await house.jump(at("2026-06-11T05:50:00"))
    assert house.sent() == []
    await house.minutes(20)  # 06:10, and the cheap price ended at 06:00
    assert house.sent() == [(OFF, {"entity_id": PUMP})]


async def test_a_start_by_hand_after_the_restart_is_left_alone(house: House) -> None:
    """HECS started the pump last night. This morning somebody else did."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T23:30:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(10)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await stop(house)
    house.hass.states.async_set(PUMP, "off")
    await start_again(house, "2026-06-11T06:00:00")
    await house.minutes(5)
    house.calls.clear()
    house.hass.states.async_set(PUMP, "on")
    await house.minutes(60)
    assert house.sent() == []


async def test_a_new_day_after_a_restart_starts_at_zero(house: House) -> None:
    """Yesterday's run time and hand-off end with yesterday."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T23:30:10"))
    await house.start(parts=[pump()])
    control = house.hub.loads["pump"].control
    control.minutes_today, control.hands_off = 300.0, True
    await stop(house)
    await start_again(house, "2026-06-11T00:05:00")
    control = house.hub.loads["pump"].control
    assert (control.minutes_today, control.hands_off) == (0.0, False)


# ------------------------------------------------------------------ life-09


@pytest.mark.parametrize(
    "restart",
    [pytest.param(False, id="stays_up_control"), pytest.param(True, id="restart")],
)
async def test_life_09_a_day_is_learned_over_a_restart(
    house: House, hass_storage: dict[str, Any], restart: bool
) -> None:
    """A finished day in the history is learned, also when midnight was missed."""
    house.freezer.move_to(at("2026-06-10T23:40:10"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=50.0)
    assert len(rows) == 24
    await restart_with(house, hass_storage, rows=rows)
    assert house.hub.load_model.days_learned == 0
    if restart:
        await stop(house)
        await start_again(house, "2026-06-11T00:05:00")
    else:
        await house.jump(at("2026-06-11T00:05:00"))
    await house.minutes(2)
    # One day of 24 full hours is one learned day.
    assert house.hub.load_model.days_learned == 1
