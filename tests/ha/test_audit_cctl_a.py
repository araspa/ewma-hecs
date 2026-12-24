# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery step: giving back while aside, the import limit, honest reasons."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.meters import Meters

from .common import (
    CHARGING,
    FLAT,
    FRONIUS,
    GRID,
    HOLDING,
    MODE,
    NORMAL,
    TOU,
    House,
)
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


# ---------------------------------------------------------------- planner-03


async def full_night(house: House, sky: Any, **options: Any) -> None:
    """A cheap night with a full battery, kept for the dear evening."""
    sky.peak = 0
    house.soc = 100
    house.load = 1.5
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": TOU, "import_limit": 5, **options})


def grid_kw(house: House) -> float:
    """What the house takes from the grid."""
    state = house.hass.states.get(GRID)
    assert state
    return float(state.state) / 1000


async def test_planner_03_the_battery_helps_above_the_import_limit(
    house: House, sky: Any
) -> None:
    """The house stays inside the import limit while the battery can help."""
    # 7 kW of use and no sun. On hold the grid gives all 7 kW, over the 5 kW
    # limit. The battery can give 5 kW, so the grid needs to give only 2 kW.
    await full_night(house, sky)
    await house.control()
    await house.minutes(10)
    assert house.mode == HOLDING
    house.load = 7.0
    await house.minutes(3)  # one high reading alone could be a glitch
    assert house.mode == NORMAL
    assert grid_kw(house) == 2.0
    assert "above its import limit" in house.state("sensor", "why")


async def test_planner_03_a_charge_without_room_lets_the_battery_help(
    house: House,
) -> None:
    """A charge that was asked for gives way to a house above the limit."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "import_limit": 5})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(3)
    assert house.mode == CHARGING
    house.load = 7.0
    await house.minutes(3)
    assert house.mode == NORMAL
    assert grid_kw(house) == 2.0


async def test_planner_03_a_house_inside_the_limit_keeps_the_hold(
    house: House, sky: Any
) -> None:
    """A busy house that fits inside the limit does not use the kept charge."""
    await full_night(house, sky)
    await house.control()
    await house.minutes(10)
    before = orders(house)
    house.load = 4.0
    await house.minutes(3)
    assert house.mode == HOLDING
    assert orders(house) == before


async def test_planner_03_the_reserve_is_not_spent_on_the_limit(
    house: House, sky: Any
) -> None:
    """The charge the owner keeps back is not used to stay inside the limit."""
    await holding(house, sky, {"import_limit": 5})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=45)
    await house.minutes(10)
    assert house.mode == HOLDING
    house.load = 7.0
    await house.minutes(3)
    assert house.mode == HOLDING


async def test_planner_03_watch_only_sends_nothing(house: House, sky: Any) -> None:
    """Watch only sends no order, also above the import limit."""
    await full_night(house, sky, watch_only=True)
    await house.minutes(5)
    house.load = 7.0
    await house.minutes(5)
    assert house.sent() == []


async def test_planner_03_an_unknown_meter_says_nothing_about_the_limit(
    house: House, sky: Any
) -> None:
    """An unknown reading is not zero use, and does not call the battery in."""
    await full_night(house, sky)
    hub = house.hub
    known = Meters(load=7.0, pv=0.0, grid_in=7.0, grid_out=0.0, soc=80.0)
    assert hub._limit_needs_battery(known)
    # Either way of measuring the house is enough on its own.
    assert hub._limit_needs_battery(replace(known, load=None))
    assert hub._limit_needs_battery(replace(known, grid_in=None))
    # Without sun or grid readings nobody can say what the house takes.
    assert not hub._limit_needs_battery(replace(known, pv=None, grid_in=None))
    # An unknown level cannot promise help.
    assert not hub._limit_needs_battery(replace(known, soc=None))


# ------------------------------------------------------------------- lead-16


async def test_lead_16_a_storm_fill_that_waits_says_so(house: House, sky: Any) -> None:
    """The reason does not say the battery fills while no order has gone out."""
    # The battery went back to normal less than five minutes ago, so the storm
    # fill has to wait for its turn. In that time nothing charges.
    warning = "binary_sensor.test_storm_warning"
    house.hass.states.async_set(warning, "off")
    sky.peak = 100
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "storm": warning})
    await house.control()
    await house.minutes(10)
    assert "waiting" not in house.state("sensor", "why")  # nothing to wait for
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(2)
    await house.call("hecs.back_to_auto")
    await house.tick()
    assert house.mode == NORMAL
    before = len(orders(house))
    house.hass.states.async_set(warning, "on")
    house.hub.replan()  # as it does by itself within minutes
    await house.minutes(2)
    assert house.mode == NORMAL
    assert orders(house)[before:] == []
    why = house.state("sensor", "why")
    assert "Filling to at least 80% for the storm reserve" in why
    assert "waiting a few minutes after the last change" in why
    # Its turn comes: the order goes out, and the reason no longer says it waits.
    await house.minutes(5)
    assert house.mode == CHARGING
    why = house.state("sensor", "why")
    assert "storm" in why.lower()
    assert "waiting" not in why
