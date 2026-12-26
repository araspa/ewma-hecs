# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still does, and leaves alone, when it stops, is disabled or comes back."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.hecs import care, coordinator

from .common import CHARGING, HOLDING, MODE, NORMAL, House, at
from .insight_helpers import notes
from .test_audit_cctl_a import ALWAYS, NOTE, step_aside
from .test_audit_coord_life import (
    FIRST,
    OFF,
    ON,
    SECOND,
    charging,
    disable,
    start_again,
    stop,
    targets,
    two_loads,
    wrap,
)
from .test_cars import SWITCH, Charger, begin
from .test_load_boost import TANK, add_tank, setting, tank, writes
from .test_loads import PUMP, add_pump, device, pump
from .test_outside import holding, orders


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """HECS waits for nothing here, because the clock of a test stands still."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0)


def ignores(house: House, count: int) -> None:
    """The inverter takes every order, but the first `count` back to normal do nothing."""
    left = [count]

    async def select(call: ServiceCall) -> None:
        option = call.data["option"]
        if option == NORMAL and left[0]:
            left[0] -= 1
            return
        old = house.hass.states.get(MODE)
        assert old
        house.hass.states.async_set(MODE, option, old.attributes)

    house.hass.services.async_register("input_select", "select_option", select)


# ------------------------------------------------------------------ life-13


@pytest.mark.parametrize(
    "slow",
    [
        pytest.param(False, id="between_updates_control"),
        pytest.param(True, id="in_an_update"),
    ],
)
async def test_life_13_disabling_during_an_update_leaves_nothing_on(
    house: House, hass_storage: dict[str, Any], slow: bool
) -> None:
    """An update that waits for a slow switch starts nothing that is then left on."""
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=await two_loads(house))
    await house.control()
    hub = house.hub
    asked, answer = asyncio.Event(), asyncio.Event()
    if not slow:
        answer.set()

    async def waits(call: ServiceCall) -> None:
        if FIRST in targets(call):
            asked.set()
            await answer.wait()

    wrap(house, ON, waits)
    house.calls.clear()
    for key in ("first", "second"):  # as the action hecs.run_load does
        hub.loads[key].control.run_until = dt_util.utcnow().timestamp() + 3600
    house.freezer.tick(30)
    house.report(30)
    update = house.hass.async_create_task(hub.async_refresh())
    first = house.hass.async_create_task(asked.wait())
    await asyncio.wait({update, first}, return_when=asyncio.FIRST_COMPLETED)
    assert asked.is_set()
    if not slow:
        await update
    stopping = house.hass.async_create_task(disable(house))
    for _ in range(50000):  # until the stop is waiting for the update
        if hub._closing:
            break
        await asyncio.sleep(0)
    assert hub._closing
    answer.set()
    await update
    await stopping
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry
    assert house.entry.state is ConfigEntryState.NOT_LOADED
    left_on = [e for e in (FIRST, SECOND) if house.hass.states.is_state(e, "on")]
    assert left_on == [], house.sent()
    assert house.sent() == [
        (ON, {"entity_id": FIRST}),
        (ON, {"entity_id": SECOND}),
        (OFF, {"entity_id": FIRST}),
        (OFF, {"entity_id": SECOND}),
    ]
    # Saved too: when it is enabled again, HECS knows it asked for these stops.
    saved = hass_storage[f"hecs.{house.entry.entry_id}"]["data"]["loads"]
    assert [saved[key]["asked_off"] for key in ("first", "second")] == [True, True]


@pytest.mark.parametrize(
    "mode", [pytest.param("solar", id="solar_control"), pytest.param("now", id="now")]
)
async def test_life_13_disabling_stops_the_car_in_every_mode(
    house: House, mode: str
) -> None:
    """A car HECS started is stopped on disabling, also in the mode Charge now."""
    car = Charger(house)
    house.soc, house.pv = 100, 4.0
    await car.add()
    await begin(house, "2026-06-10T11:00", mode)
    await house.minutes(8)
    assert car.on
    assert house.hub.cars["car"].control.ours
    house.calls.clear()
    await disable(house)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert not car.on
    assert house.sent(ON) == []
    assert house.sent(OFF) == [(OFF, {"entity_id": SWITCH})]


async def test_disabling_leaves_a_car_started_by_hand(house: House) -> None:
    """HECS only stops what it started itself."""
    car = Charger(house)
    house.soc = 100
    await car.add()
    await begin(house, "2026-06-10T11:00", "off")
    await house.call(ON, SWITCH)
    await house.minutes(3)
    assert car.on
    house.calls.clear()
    await disable(house)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert car.on
    assert house.sent() == []


# --------------------------------------------------------- lead-39, lead-09


@pytest.mark.parametrize(
    "hangs", [pytest.param(False, id="answers_control"), pytest.param(True, id="hangs")]
)
async def test_lead_39_a_switch_that_never_answers_holds_up_nothing(
    hass: HomeAssistant,
    house: House,
    caplog: pytest.LogCaptureFixture,
    hangs: bool,
) -> None:
    """The other loads still go off, and a hotter tank is still put back."""
    await add_pump(house)
    add_tank(hass, house)
    house.extra = lambda: float(
        hass.states.is_state(TANK, "eco") + hass.states.is_state(PUMP, "on")
    )
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 5.0
    await house.start(parts=[pump(), tank()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.minutes(8)
    assert hass.states.is_state(PUMP, "on")
    assert hass.states.is_state(TANK, "eco")
    assert setting(hass) == 70

    waiting = asyncio.Event()

    async def never(call: ServiceCall) -> None:
        if hangs and PUMP in targets(call):
            waiting.set()
            await asyncio.Event().wait()

    wrap(house, OFF, never)
    house.calls.clear()
    stopping = hass.async_create_task(disable(house))
    for _ in range(50000):
        if stopping.done():
            break
        await asyncio.sleep(0)
        if waiting.is_set():
            house.freezer.tick(1)  # the clock of the simulated house
    assert stopping.done()
    await stopping
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (hass.states.is_state(TANK, "off"), setting(hass)) == (True, 60)
    assert writes(house) == [60]
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
    assert ("Could not stop" in caplog.text) is hangs


# ------------------------------------------------------ lead-40, control-02


@pytest.mark.parametrize(
    "lost", [pytest.param(0, id="works_control"), pytest.param(1, id="ignored")]
)
async def test_lead_40_a_release_that_did_nothing_is_not_forgotten(
    house: House, lost: int
) -> None:
    """HECS looks again when it is back: an order that was taken may not have worked."""
    await charging(house)
    ignores(house, lost)
    house.calls.clear()
    await stop(house)
    assert orders(house) == [NORMAL]
    assert house.mode == (CHARGING if lost else NORMAL)
    await start_again(house)
    await house.minutes(20)
    assert house.mode == NORMAL
    # The one at the stop, and one more only when the battery was still charging.
    assert orders(house) == [NORMAL] * (1 + lost)
    assert not house.hub.battery.owned


async def test_lead_40_another_controller_is_not_disturbed_after_a_restart(
    house: House, sky: Any
) -> None:
    """A battery given back while something else steers it is not HECS's any more."""
    inverter, _ = await step_aside(house, sky, ALWAYS)
    inverter.misses = 0
    await stop(house)
    assert house.mode == NORMAL
    house.calls.clear()
    await start_again(house)
    await house.minutes(5)
    assert house.sent() == []


async def test_lead_40_a_charge_of_the_owner_after_a_hold_is_left_alone(
    house: House, sky: Any
) -> None:
    """HECS only held the battery, so a charge it finds later is not its own."""
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    await stop(house)
    assert house.mode == NORMAL
    house.calls.clear()
    house.battery = 3.0
    await start_again(house)
    await house.minutes(5)
    assert house.sent() == []


# --------------------------------------------------------------- control-01


async def test_control_01_the_note_goes_when_the_stop_gave_the_battery_back(
    house: House, sky: Any
) -> None:
    """Nobody is told to look at a battery that is back to normal."""
    inverter, _ = await step_aside(house, sky, ALWAYS)
    await house.minutes(10)
    assert NOTE in notes(house.hass)
    inverter.misses = 0
    await stop(house)
    assert house.mode == NORMAL
    assert NOTE not in notes(house.hass)
