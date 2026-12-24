# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what a restart in the middle of the day does to panels and pumps."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from .common import House, at
from .test_loads import PUMP, add_pump, pump, set_mode

EAST = "sensor.test_string_east"
WEST = "sensor.test_string_west"

ON = ("input_boolean.turn_on", {"entity_id": PUMP})
OFF = ("input_boolean.turn_off", {"entity_id": PUMP})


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


async def sunny_day(house: House, restart_at_noon: bool) -> list[str]:
    """East makes 2 kW before noon and west after noon, each 15 kWh in all."""
    house.freezer.move_to(at("2026-06-10T05:50:10"))
    report = house.report

    def with_strings(seconds: float = 0.0) -> None:
        now = dt_util.now()
        east, west = 0.0, 0.0
        if 6 <= now.hour < 18:
            east, west = (2.0, 0.5) if now.hour < 12 else (0.5, 2.0)
        house.pv = east + west
        report(seconds)
        for name, kw in ((EAST, east), (WEST, west)):
            house.hass.states.async_set(
                name,
                str(round(kw * 1000)),
                {"unit_of_measurement": "W", "device_class": "power"},
                force_update=True,
            )

    object.__setattr__(house, "report", with_strings)
    await house.start({"solar_strings": [EAST, WEST]})
    # Twenty days on which each string made half of the energy.
    learned = {"value": 0.5, "n": 20, "rejected": 0}
    house.hub.strings.load({EAST: learned, WEST: learned})
    await house.tick(186, 120)  # to 12:02
    if restart_at_noon:
        await restart(house)
    await house.tick(184, 120)  # to 18:10
    await house.jump(at("2026-06-10T23:58:10"))
    await house.minutes(4)
    assert dt_util.now().day == 11
    assert house.hub.strings.share[EAST].n >= 20
    return [str(v) for k, v in house.hub.data.problems.items() if k == "panels"]


async def test_life_08_restart_at_noon_does_not_blame_the_panels(house: House) -> None:
    """Healthy panels are not reported after a normal day with a restart in it."""
    # Seen after noon: east 3 kWh of 15 kWh, 20% where 50% is usual.
    assert await sunny_day(house, restart_at_noon=True) == []


async def test_life_08_control_day_without_a_restart(house: House) -> None:
    """The same day without a restart gives no panel warning."""
    assert await sunny_day(house, restart_at_noon=False) == []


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


async def _rest_after_a_stop(house: House, reload: bool) -> float:
    """Minutes between a stop and the next start, with the sun back at once."""
    await _pump_is_running_for_hecs(house, min_off=30)
    await set_mode(house, "solar")
    house.pv = 0.0
    while house.sent()[-1] != OFF:
        await house.tick()
        assert dt_util.now().hour < 12
    stopped = dt_util.now()
    assert house.sent() == [ON, OFF]
    house.pv = 3.0
    if reload:
        await restart(house)
    while house.sent()[-1] != ON:
        await house.tick()
        assert dt_util.now().hour < 13
    return (dt_util.now() - stopped).total_seconds() / 60


async def test_life_12_reload_keeps_the_shortest_rest(house: House) -> None:
    """A pump with a shortest rest of 30 minutes rests 30 minutes over a reload."""
    assert await _rest_after_a_stop(house, reload=True) >= 30


async def test_life_12_control_rest_without_a_reload(house: House) -> None:
    """Without a reload the pump rests 30 minutes and then starts again."""
    assert 30 <= await _rest_after_a_stop(house, reload=False) <= 33
