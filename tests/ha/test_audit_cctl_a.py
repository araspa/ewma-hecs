# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery step: giving back while aside, the import limit, honest reasons."""

from __future__ import annotations

from typing import Any

from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from .common import CHARGING, FLAT, FRONIUS, HOLDING, MODE, NORMAL, House
from .test_outside import holding, orders, something_else_charges

NOTE = "hecs_hand_back"
ALWAYS = 10**6


class Inverter:
    """The storage mode selector, which can miss orders to go back to normal."""

    def __init__(self, house: House, misses: int) -> None:
        """Take the place of the selector's action."""
        self.house = house
        self.misses = misses
        house.hass.services.async_register("input_select", "select_option", self.select)

    async def select(self, call: ServiceCall) -> None:
        """Take an order, or fail as a busy connection does."""
        option = call.data["option"]
        if option == NORMAL and self.misses:
            self.misses -= 1
            raise HomeAssistantError("Modbus busy")
        old = self.house.hass.states.get(MODE)
        assert old
        self.house.hass.states.async_set(MODE, option, old.attributes)


def notes(house: House) -> dict[str, Any]:
    """The notes on the owner's Home Assistant screen."""
    return dict(house.hass.data.get("persistent_notification", {}))


async def step_aside(house: House, sky: Any, misses: int) -> tuple[Inverter, int]:
    """Hold the battery, then step aside for another controller.

    Returns the inverter and how many orders there were before stepping aside.
    """
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    inverter = Inverter(house, misses)
    before = len(orders(house))
    await something_else_charges(house)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    return inverter, before


# ---------------------------------------------------------------- control-01


async def test_control_01_one_order_is_enough_when_it_arrives(
    house: House, sky: Any
) -> None:
    """An order that gives the battery back and arrives is never sent again."""
    _, before = await step_aside(house, sky, 0)
    await house.minutes(60)
    assert orders(house)[before:] == [NORMAL]
    assert house.mode == NORMAL
    assert NOTE not in notes(house)


async def test_control_01_a_missed_give_back_is_sent_again(
    house: House, sky: Any
) -> None:
    """What HECS set stays HECS's to undo until the inverter takes the order."""
    # One miss, then it arrives: two orders in all, and nothing after them.
    _, before = await step_aside(house, sky, 1)
    await house.minutes(5)
    assert house.mode == NORMAL
    assert orders(house)[before:] == [NORMAL, NORMAL]
    assert not house.hub.battery.owned
    assert "inverter" not in house.hub.data.problems
    assert NOTE not in notes(house)
    sent = len(house.sent())
    await house.minutes(60)
    assert len(house.sent()) == sent


async def test_control_01_the_owner_hears_of_a_give_back_that_never_works(
    house: House, sky: Any
) -> None:
    """The owner is told when the battery cannot be put back to normal."""
    inverter, before = await step_aside(house, sky, ALWAYS)
    await house.minutes(10)
    assert NOTE in notes(house)
    assert "Modbus busy" in notes(house)[NOTE]["message"]
    assert house.mode == HOLDING
    tried = orders(house)[before:]
    assert set(tried) == {NORMAL}
    # At most one order a minute: 13 minutes of the other controller and 10 more.
    assert 3 <= len(tried) <= 24
    # The inverter answers again: it is given back once, and the note goes away.
    inverter.misses = 0
    await house.minutes(3)
    assert house.mode == NORMAL
    assert orders(house)[before:] == [*tried, NORMAL]
    assert NOTE not in notes(house)
    assert "inverter" not in house.hub.data.problems


async def test_control_01_control_off_still_gives_the_battery_back(
    house: House, sky: Any
) -> None:
    """Switching control off gives back a battery that HECS still holds."""
    inverter, _ = await step_aside(house, sky, ALWAYS)
    inverter.misses = 0
    house.hub.battery.sent_at = float("-inf")  # the next try is due at once
    await house.control(False)
    await house.tick()
    assert house.mode == NORMAL


async def test_control_01_stopping_still_gives_the_battery_back(
    house: House, sky: Any
) -> None:
    """Stopping HECS gives back a battery that it still holds."""
    inverter, _ = await step_aside(house, sky, ALWAYS)
    inverter.misses = 0
    assert house.entry
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.mode == NORMAL


async def test_control_01_a_charge_that_will_not_stop_is_not_forgotten(
    house: House,
) -> None:
    """A charge HECS started stays HECS's to end, also after stepping aside."""
    # The charge ends, but the inverter misses every order to stop. After ten
    # minutes that looks like another controller, and HECS steps aside.
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    inverter = Inverter(house, ALWAYS)
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(3)
    assert house.mode == CHARGING
    await house.call("hecs.back_to_auto")
    await house.minutes(14)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    assert house.mode == CHARGING
    inverter.misses = 0
    await house.minutes(3)
    assert house.mode == NORMAL
