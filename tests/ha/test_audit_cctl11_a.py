# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A hold that has to end a grid charge, and did not. All made up."""

from __future__ import annotations

from typing import Any

from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.planner import HOLD
from custom_components.hecs.inverters import Request

from .common import CHARGING, FLAT, FRONIUS, HOLDING, MODE, NORMAL, House
from .test_audit_cctl6_a import STORM
from .test_audit_coord_life import wrap
from .test_selftest import modes

SELECT = "input_select.select_option"
HOLD_IT = (SELECT, {"entity_id": MODE, "option": HOLDING})


def misses(house: House, count: int) -> None:
    """Make the inverter refuse the next orders to hold."""
    left = [count]

    async def refuse(call: ServiceCall) -> None:
        if call.data["option"] == HOLDING and left[0]:
            left[0] -= 1
            raise HomeAssistantError("The inverter is away")

    wrap(house, SELECT, refuse)


async def first_hold(
    hass: HomeAssistant,
    house: House,
    sky: Any,
    missed: int = 0,
    stuck: float | None = None,
) -> None:
    """A storm warning fills the battery, until the house nears its 5 kW limit.

    The house then uses 4.9 kW, so there is no room to charge. The first order to
    hold goes out here. From before that on, the battery may be `stuck` at a power.
    """
    sky.peak = 0
    hass.states.async_set(STORM, "on")
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "storm": STORM, "import_limit": 5})
    await house.control()
    await house.minutes(10)
    assert house.mode == CHARGING
    misses(house, missed)
    house.load, house.battery = 4.9, stuck
    for _ in range(10):
        await house.tick()
        if HOLDING in modes(house):
            break
    assert house.sent()[-1] == HOLD_IT
    house.calls.clear()


async def test_lead_311_a_refused_hold_is_asked_again(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The inverter misses the hold twice and charges on. It is asked each minute."""
    await first_hold(hass, house, sky, missed=2)
    assert house.mode == CHARGING
    await house.minutes(1)
    assert house.sent() == [HOLD_IT]
    assert house.mode == CHARGING
    assert "did not take the order" in house.hub.data.problems["inverter"]
    await house.minutes(1)
    assert house.sent() == [HOLD_IT] * 2
    assert house.mode == HOLDING
    await house.minutes(5)
    assert house.sent() == [HOLD_IT] * 2
    assert "inverter" not in house.hub.data.problems


async def test_lead_311_a_hold_that_does_nothing_ends_after_five_tries(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The inverter says yes and charges on at 3 kW. Four more tries, then it is told.

    The mode already shows the hold, so the tries bring no call to the helper here.
    """
    await first_hold(hass, house, sky, stuck=3.0)
    asked: list[str] = []
    send = house.hub.inverter.send

    async def note(request: Request, context: Context | None = None) -> None:
        asked.append(request.mode)
        await send(request, context)

    house.hub.inverter.send = note  # type: ignore[method-assign]
    await house.minutes(8)
    assert asked == [HOLD] * 4
    assert house.sent() == []
    told = house.hub.data.problems["inverter"]
    assert told == "The battery did not hold when asked"


async def test_lead_311_a_hold_that_worked_is_sent_once(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The charge ended. A charge that somebody starts later brings no quick order."""
    await first_hold(hass, house, sky)
    assert house.mode == HOLDING
    await house.minutes(3)
    house.battery = 3.0
    await house.minutes(5)
    assert house.sent() == []


async def test_lead_312_a_refused_hold_is_asked_again_while_a_charge_waits(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The house uses less again, so the plan charges, but that waits five minutes.

    The refused hold does not wait with it: it goes out again a minute later.
    """
    await first_hold(hass, house, sky, missed=1)
    house.load = 0.5
    await house.minutes(1.5)
    assert house.sent() == [HOLD_IT]
    assert house.mode == HOLDING
    await house.minutes(2.5)
    assert house.sent() == [HOLD_IT]
    await house.minutes(1.5)
    assert modes(house) == [HOLDING, CHARGING]


async def test_lead_312_watch_only_sends_no_hold(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """Watch only from the refused hold on: the charge is given back, nothing else."""
    await first_hold(hass, house, sky, missed=99)
    house.load = 0.5
    assert house.entry
    hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(7)
    assert house.hub.watch_only
    assert house.sent() == [(SELECT, {"entity_id": MODE, "option": NORMAL})]
    assert house.mode == NORMAL
