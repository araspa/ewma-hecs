# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery test whose last order did not reach the inverter. All made up."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.planner import CHARGE

from .common import CHARGING, MODE, NORMAL, SELLING, House
from .test_battery_test_end_missing_prices import no_grid_meter, selling_test
from .test_selftest import modes, press
from .test_state_across_stop_and_error import wrap

SELECT = "input_select.select_option"
BACK = (SELECT, {"entity_id": MODE, "option": NORMAL})


def misses(house: House, count: int) -> None:
    """Make the inverter refuse the next orders back to normal."""
    left = [count]

    async def refuse(call: ServiceCall) -> None:
        if call.data["option"] == NORMAL and left[0]:
            left[0] -= 1
            raise HomeAssistantError("The inverter is away")

    wrap(house, SELECT, refuse)


async def end_test(hass: HomeAssistant, house: House, how: str) -> None:
    """End the sale of the test. The first order back to normal goes out here."""
    if how == "short_outage":
        await no_grid_meter(hass, house, 30)
        await house.tick()
    else:
        await press(house, "stop_test")
        if not house.sent():
            await house.tick()
    assert house.sent() == [BACK]


@pytest.mark.parametrize(
    ("how", "missed"), [("short_outage", 1), ("stopped", 1), ("stopped", 0)]
)
async def test_the_end_of_a_test_is_asked_again(
    hass: HomeAssistant, house: House, sky: Any, how: str, missed: int
) -> None:
    """The inverter misses the end of a sale: it is asked again a minute later.

    The plan wants to charge. That change still comes five minutes after the end.
    Takes over ten seconds: the test has to get to its sale first.
    """
    await selling_test(hass, house, sky)
    misses(house, missed)
    await end_test(hass, house, how)
    assert house.mode == (SELLING if missed else NORMAL)
    await house.minutes(1.5)
    assert house.sent() == [BACK] * (1 + missed)
    assert house.mode == NORMAL
    await house.minutes(2.5)
    assert house.sent() == [BACK] * (1 + missed)
    await house.minutes(1.5)
    assert modes(house) == [NORMAL] * (1 + missed) + [CHARGING]


async def test_a_mode_chosen_after_the_test_is_left_alone(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The missed end arrived. With Control off a person's own sale then goes on."""
    await selling_test(hass, house, sky)
    misses(house, 1)
    await end_test(hass, house, "stopped")
    await house.control(on=False)
    await house.minutes(3)
    assert house.sent() == [BACK, BACK]
    house.calls.clear()
    chosen = {"entity_id": MODE, "option": SELLING}
    await house.call(SELECT, MODE, option=SELLING)
    await house.minutes(12)
    assert house.sent() == [(SELECT, chosen)]
    assert house.mode == SELLING


async def test_watch_only_sends_nothing_after_the_test(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The missed end arrived. In Watch only no order follows, whatever the plan."""
    await selling_test(hass, house, sky)
    misses(house, 1)
    await end_test(hass, house, "short_outage")
    await house.minutes(2)
    assert house.sent() == [BACK, BACK]
    house.calls.clear()
    assert house.entry
    hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(12)
    assert house.hub.watch_only
    assert house.hub.data.action == CHARGE
    assert house.written() == []
