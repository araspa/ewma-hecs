# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Letting go: what stays HECS's own after a stop, without meters, or with no answer."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import coordinator
from custom_components.hecs.inverters import InverterError

from .common import BATTERY, CHARGING, GRID, MODE, NORMAL, House
from .test_audit_coord_life import (
    OFF,
    ON,
    charging,
    disable,
    start_again,
    stop,
    wrap,
)
from .test_audit_cstop_a import ignores
from .test_cars import SWITCH, Charger, begin
from .test_loads import PUMP
from .test_outside import orders
from .test_safety_net import running_pump


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tries of a hand back follow each other at once."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


# ----------------------------------------------------------------- lead-62


async def delete(house: House) -> None:
    """The owner deletes HECS."""
    assert house.entry
    await house.hass.config_entries.async_remove(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def enable(house: House) -> None:
    """The owner enables HECS again, and it runs for 25 minutes."""
    assert house.entry
    house.report()
    await house.hass.config_entries.async_set_disabled_by(house.entry.entry_id, None)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    # Longer than the shortest run of 15 minutes and the 5 minutes without sun.
    await house.minutes(25)
    assert house.hub.control


@pytest.mark.parametrize("then", [delete, enable])
async def test_lead_62_a_pump_started_by_hand_after_the_stop_is_left_on(
    house: House, then: Any
) -> None:
    """HECS switched its pump off when it was disabled, so a later start is not its."""
    await running_pump(house)
    house.calls.clear()
    await disable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    house.freezer.tick(600)
    await house.call(ON, PUMP)  # by the owner
    house.freezer.tick(600)
    house.calls.clear()
    await then(house)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_lead_62_a_switch_that_reports_late_is_no_different(house: House) -> None:
    """The pump went off just after the stop, and the owner switched it on later."""
    await running_pump(house)

    async def accepted(_call: ServiceCall) -> None:
        """The switch takes the order. Its state follows seconds later."""

    house.hass.services.async_register("input_boolean", "turn_off", accepted)
    house.calls.clear()
    await disable(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    for seconds, state in ((5, "off"), (600, "on")):
        house.freezer.tick(seconds)
        house.hass.states.async_set(PUMP, state)
    house.calls.clear()
    await delete(house)
    assert house.sent() == []


@pytest.mark.parametrize("away", [False, True])
async def test_a_pump_that_could_not_be_stopped_is_stopped_on_deleting(
    house: House, away: bool
) -> None:
    """The pump HECS started is still on, so it is still for HECS to stop."""
    await running_pump(house)
    fails = [True]

    async def broken(_call: ServiceCall) -> None:
        if fails[0]:
            raise HomeAssistantError("not now")

    wrap(house, OFF, broken)
    await disable(house)
    assert house.hass.states.is_state(PUMP, "on")
    if away:  # and it comes back, still running
        for state in ("unavailable", "on"):
            house.freezer.tick(60)
            house.hass.states.async_set(PUMP, state)
    fails[0] = False
    house.freezer.tick(60)
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")


async def test_lead_62_a_car_started_by_hand_after_the_stop_is_left_charging(
    house: House,
) -> None:
    """The same for a car: its charge after the stop is the owner's."""
    car = Charger(house)
    house.soc, house.pv = 100, 4.0
    await car.add()
    await begin(house, "2026-06-10T11:00", "solar")
    await house.minutes(8)
    assert house.hub.cars["car"].control.ours
    await disable(house)
    assert not car.on
    house.freezer.tick(600)
    await house.call(ON, SWITCH)  # by the owner
    house.freezer.tick(60)
    house.report()
    house.calls.clear()
    await delete(house)
    assert house.sent() == []
    assert car.on


# ----------------------------------------------------------------- lead-63


def blind(house: House) -> list[bool]:
    """The grid and battery meters stop answering, until the first item is False."""
    real, lost = house.report, [True]

    def report(seconds: float = 0.0) -> None:
        real(seconds)
        if lost[0]:
            for meter in (GRID, BATTERY):
                house.hass.states.async_set(meter, "unavailable")

    house.report = report  # type: ignore[method-assign]
    return lost


@pytest.mark.parametrize("dark", [False, True], ids=["meters_control", "no_meters"])
async def test_lead_63_no_meters_after_a_restart_are_no_good_news(
    house: House, dark: bool
) -> None:
    """The battery still charges from the grid, and HECS still owes it the way back."""
    await charging(house)
    ignores(house, 1)
    house.calls.clear()
    await stop(house)
    assert (orders(house), house.mode) == ([NORMAL], CHARGING)
    lost = blind(house)
    lost[0] = dark
    house.calls.clear()
    await start_again(house)
    await house.minutes(12)
    assert house.mode == NORMAL
    # The inverter shows normal, so it is not told the same again. But nobody saw it on
    # the meters, so HECS does not call it done.
    assert orders(house) == [NORMAL]
    assert house.hub.battery.owned is dark
    # The meters are back and show a battery at rest. Now it is seen, and done.
    lost[0] = False
    await house.minutes(20)
    assert orders(house) == [NORMAL]
    assert not house.hub.battery.owned


async def test_lead_63_a_release_without_meters_is_sent_again(house: House) -> None:
    """Without a restart too: an order that nobody saw work is repeated."""
    await charging(house)
    ignores(house, 1)
    blind(house)
    house.calls.clear()
    await house.minutes(8)
    assert orders(house)[:2] == [NORMAL, NORMAL]
    assert house.mode == NORMAL


async def test_lead_63_a_second_stop_without_meters_does_not_forget_it(
    house: House,
) -> None:
    """Two restarts in a row, the first with no meters. The third start can see."""
    await charging(house)
    ignores(house, 2)
    await stop(house)
    lost = blind(house)
    await start_again(house)
    await house.minutes(2)
    house.calls.clear()
    await stop(house)
    assert (orders(house), house.mode) == ([NORMAL], CHARGING)
    lost[0] = False
    await start_again(house)
    await house.minutes(5)
    assert house.mode == NORMAL
    assert orders(house) == [NORMAL, NORMAL]


async def test_lead_63_control_off_leaves_the_battery_to_the_owner(
    house: House,
) -> None:
    """With control off and no meters HECS tries three times, then keeps quiet."""
    await charging(house)
    blind(house)
    await house.tick()
    house.calls.clear()
    await house.control(on=False)
    await house.minutes(10)
    assert orders(house) == [NORMAL]
    assert (house.hub.battery.tries, house.hub.battery.owned) == (3, True)
    old = house.hass.states.get(MODE)
    assert old
    house.hass.states.async_set(MODE, CHARGING, old.attributes)  # by the owner
    await house.minutes(30)
    assert orders(house) == [NORMAL]
    assert house.mode == CHARGING


async def test_lead_63_an_order_that_arrived_is_no_problem_any_more(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first order is refused and the second one taken: no old problem stays."""
    await charging(house)
    real, tries = house.hub.inverter.send, 0

    async def shaky(*args: Any) -> None:
        nonlocal tries
        tries += 1
        if tries == 1:
            raise InverterError("busy")
        await real(*args)

    monkeypatch.setattr(house.hub.inverter, "send", shaky)
    blind(house)
    for _ in range(14):
        await house.tick()
        if tries:
            break
    assert house.hub.battery.problem == "busy"
    await house.minutes(2)
    assert house.mode == NORMAL
    assert house.hub.battery.problem is None
