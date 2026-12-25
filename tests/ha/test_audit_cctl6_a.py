# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The end of a battery test and the prices Amber does not give. All made up."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .common import FLAT, FRONIUS, GRID, NORMAL, SELLING, House
from .test_selftest import modes, press

STORM = "binary_sensor.test_storm_warning"


# ------------------------------------- lead-104: the end of the test itself


async def selling_test(hass: HomeAssistant, house: House, sky: Any) -> None:
    """The battery test sells, with control on and a plan that wants to charge."""
    sky.peak = 0
    house.load = 1.0
    hass.states.async_set(STORM, "on")
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "storm": STORM})
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.control()
    await house.minutes(10)
    await press(house, "test_control")
    for _ in range(30):
        await house.tick()
        if house.mode == SELLING:
            break
    assert house.mode == SELLING
    house.calls.clear()


async def no_grid_meter(hass: HomeAssistant, house: House, seconds: int) -> None:
    """The grid meter gives nothing for some time, one update every 30 seconds."""
    for _ in range(seconds // 30):
        house.freezer.tick(30)
        house.report(30)
        hass.states.async_set(GRID, "unavailable")
        await house.hub.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.data.why.startswith("Waiting for")


async def test_lead_104_the_sale_of_a_test_ends_after_a_short_outage(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A test that lost its meters gives the battery back at the next reading."""
    await selling_test(hass, house, sky)
    await no_grid_meter(hass, house, 30)
    await house.tick(2)
    assert modes(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_104_a_long_outage_gives_the_battery_back_once(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """After five minutes without meters it is given back, and not a second time."""
    await selling_test(hass, house, sky)
    await no_grid_meter(hass, house, 360)
    assert modes(house) == [NORMAL]
    await house.tick(2)
    assert modes(house).count(NORMAL) == 1
