# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stepping aside when something else steers the battery."""

from __future__ import annotations

import sys
from typing import Any

from homeassistant.core import Context, HomeAssistant

from custom_components.hecs.core.planner import SELF_USE
from custom_components.hecs.guard import Guard
from custom_components.hecs.inverters import InverterError, Request

from .common import FLAT, FRONIUS, HOLDING, MODE, NORMAL, House, at


async def holding(house: House, sky: Any, options: dict[str, Any]) -> None:
    """An evening at the reserve: HECS holds the battery."""
    sky.peak = 0
    house.soc = 45
    house.load = 2.0
    house.freezer.move_to(at("2026-06-10T18:00:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, **options})


async def something_else_charges(house: House, ticks: int = 26) -> None:
    """Another controller charges the battery from the grid, slowly enough."""
    house.battery = 1.5
    start = house.soc
    for index in range(ticks):
        # The level rises, but stays close to the reserve, so HECS keeps holding.
        house.soc = start + index * 0.05
        await house.tick()


def orders(house: House) -> list[str]:
    """The modes sent to the inverter."""
    return [
        c[1]["option"]
        for c in house.sent("input_select.select_option")
        if c[1].get("entity_id") in (MODE, [MODE])
    ]


async def test_hold_then_outside_control_sends_one_release(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    assert house.state("binary_sensor", "stepped_aside") == "off"
    before = len(orders(house))
    await something_else_charges(house)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    attrs = house.attributes("binary_sensor", "stepped_aside")
    assert "charged the battery from the grid" in attrs["reason"]
    assert attrs["until"]
    released = orders(house)[before:]
    assert released == [NORMAL]
    assert house.mode == NORMAL
    sent = len(house.sent())
    await house.minutes(60)
    assert len(house.sent()) == sent
    assert "only watching" in house.state("sensor", "why")


async def test_a_failed_release_is_repeated_and_still_owed_on_stop(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    hub = house.hub
    tries: list[str] = []
    original = hub.inverter.send

    async def broken(request: Request, _context: Context | None = None) -> None:
        tries.append(request.mode)
        raise InverterError("The inverter is away")

    hub.inverter.send = broken  # type: ignore[method-assign]
    await something_else_charges(house)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    assert tries[-1] == SELF_USE
    count = len(tries)
    # The battery is still on hold, so HECS asks again every minute, and for
    # nothing else, however long it stays aside.
    await house.minutes(90)
    assert tries[count:] == [SELF_USE] * 90
    hub.inverter.send = original  # type: ignore[method-assign]
    # Stopping HECS hands the battery back: no order to do so ever arrived.
    assert house.mode == HOLDING
    before = len(orders(house))
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert orders(house)[before:] == [NORMAL]
    assert house.mode == NORMAL


async def test_watch_only_sends_nothing(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await holding(house, sky, {"watch_only": True})
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    await something_else_charges(house)
    await house.minutes(30)
    assert house.sent() == []
    assert house.state("binary_sensor", "stepped_aside") == "off"


async def test_take_back_puts_hecs_in_charge_and_survives_a_restart(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    await something_else_charges(house)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    # A restart keeps HECS aside.
    saved = house.hub.guard.dump()
    fresh = Guard(house.hub)
    fresh.load(saved)
    now = house.hub.guard.outside.last_ts or 0.0
    assert fresh.outside.aside(now)
    # The one order that gave the battery back is not sent again after a restart.
    assert fresh.released
    house.battery = None
    await house.call("button.press", house.entity("button", "take_back"))
    await house.tick()
    assert house.state("binary_sensor", "stepped_aside") == "off"
    assert "aside" not in house.hub.data.problems


async def test_stepping_aside_after_give_ups_is_saved_at_once(
    house: House, monkeypatch: Any
) -> None:
    """The third ignored order of a day steps HECS aside, and that is saved soon."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    hub = house.hub
    now = hub.guard.outside
    stamp = __import__("time").time() - 60
    now.give_ups = [(stamp, "earlier"), (stamp, "earlier")]
    saves: list[str] = []
    real = hub.save_soon

    def spy() -> None:
        saves.append(sys._getframe(1).f_code.co_name)
        real()

    monkeypatch.setattr(hub, "save_soon", spy)
    house.obeys = False
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(15)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    assert "watch_battery" in saves  # saved as it steps aside, not later
