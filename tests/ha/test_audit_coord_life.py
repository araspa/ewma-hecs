# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still knows, and still does, across a stop, an error or a restart."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from datetime import date
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from custom_components.hecs import coordinator
from custom_components.hecs.const import DOMAIN

from .common import CHARGING, FLAT, FRONIUS, MODE, NORMAL, TOU, House, at, part
from .insight_helpers import notes, restart_with, saved_day
from .test_cars import SWITCH, Charger, begin
from .test_loads import PUMP, add_pump, device, pump, set_mode

FIRST, SECOND = "input_boolean.test_first", "input_boolean.test_second"
ON, OFF = "input_boolean.turn_on", "input_boolean.turn_off"
SELECT = "input_select.select_option"


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tries of a hand back follow each other at once."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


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


async def crash(house: House, storage: dict[str, Any]) -> None:
    """The power fails: only what was on disk before that moment is left."""
    assert house.entry
    keys = [f"{DOMAIN}.{house.entry.entry_id}{x}" for x in ("", ".history")]
    disk = {k: deepcopy(storage[k]) for k in keys if k in storage}
    await stop(house)
    for key in keys:
        storage.pop(key, None)
    storage.update(disk)


async def two_loads(house: House) -> list[Any]:
    """Two switches of 1 kW each, and the loads behind them."""
    assert await async_setup_component(
        house.hass,
        "input_boolean",
        {"input_boolean": {"test_first": {}, "test_second": {}}},
    )
    states = house.hass.states
    house.extra = lambda: 1.0 * sum(states.is_state(e, "on") for e in (FIRST, SECOND))
    return [
        part(
            "load",
            key,
            f"Test {key}",
            {"name": f"Test {key}", "kind": "other", "entity": entity, "kw": 1.0},
        )
        for key, entity in (("first", FIRST), ("second", SECOND))
    ]


def wrap(house: House, name: str, before: Callable[[ServiceCall], Any]) -> None:
    """Run `before` ahead of a real action, as a slow or broken device would."""
    hass = house.hass
    domain, _, service = name.partition(".")
    real = hass.services.async_services_for_domain(domain)[service]

    async def wrapped(call: ServiceCall) -> None:
        await before(call)
        if (job := hass.async_run_hass_job(real.job, call)) is not None:
            await job

    hass.services.async_register(domain, service, wrapped)


def targets(call: ServiceCall) -> list[str]:
    """The entities an action was sent to."""
    ids = call.data["entity_id"]
    return [ids] if isinstance(ids, str) else list(ids)


async def charging(house: House, parts: list[Any] | None = None) -> None:
    """HECS charges the battery from the grid because somebody asked."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT}, parts)
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(5)
    assert house.mode == CHARGING


async def disable(house: House) -> None:
    """The owner disables HECS."""
    assert house.entry
    await house.hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, ConfigEntryDisabler.USER
    )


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


# ------------------------------------------------------------------ life-02


@pytest.mark.parametrize(
    "ran",
    [pytest.param(16, id="after_a_save_control"), pytest.param(5, id="soon")],
)
async def test_life_02_a_crash_does_not_orphan_a_pump(
    house: House, hass_storage: dict[str, Any], ran: int
) -> None:
    """HECS still knows after a power cut that it started the pump, and stops it."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc = 100
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(17)  # past the save that is made every 15 minutes
    house.pv = 4.0
    while house.hass.states.is_state(PUMP, "off"):
        await house.tick()
    await house.minutes(ran)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await crash(house, hass_storage)
    house.pv = 0.0
    await start_again(house)
    house.calls.clear()
    # Five minutes for a cloud and 15 for the shortest run, so 30 is plenty.
    await house.minutes(30)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]


@pytest.mark.parametrize(
    "ran",
    [pytest.param(16, id="after_a_save_control"), pytest.param(3, id="soon")],
)
async def test_life_02_a_crash_does_not_orphan_a_run_now(
    house: House, hass_storage: dict[str, Any], ran: int
) -> None:
    """A run of 30 minutes somebody asked for still ends after a power cut."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(17)
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=30)
    await house.minutes(ran)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await crash(house, hass_storage)
    await start_again(house)
    house.calls.clear()
    await house.minutes(40)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]


@pytest.mark.parametrize(
    "ran",
    [pytest.param(16, id="after_a_save_control"), pytest.param(5, id="soon")],
)
async def test_life_02_a_crash_does_not_orphan_a_car(
    house: House, hass_storage: dict[str, Any], ran: int
) -> None:
    """HECS still knows after a power cut that it started the car, and stops it."""
    car = Charger(house)
    house.soc = 100
    await car.add()
    await begin(house, "2026-06-10T10:00")
    await house.minutes(17)
    house.pv = 4.0
    while not car.on:
        await house.tick()
    await house.minutes(ran)
    await crash(house, hass_storage)
    house.pv = 0.0
    await start_again(house)
    house.calls.clear()
    await house.minutes(30)
    assert house.sent(ON) == []
    assert house.sent(OFF) == [(OFF, {"entity_id": SWITCH})]


async def test_a_crash_after_the_stop_does_not_claim_a_start_by_hand(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """HECS wrote down that its run was over, so a later start is not its own."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=16)
    await house.minutes(20)
    assert house.sent() == [(ON, {"entity_id": PUMP}), (OFF, {"entity_id": PUMP})]
    await crash(house, hass_storage)
    await house.hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": PUMP}, blocking=True
    )
    await start_again(house)
    house.calls.clear()
    await house.minutes(40)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_a_load_that_cannot_start_is_not_written_down_each_time(
    house: House, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Only a change in what HECS has switched on is worth writing to the disk."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(1)

    async def broken(call: ServiceCall) -> None:
        raise HomeAssistantError("busy")

    wrap(house, ON, broken)
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(1)
    writes: list[Any] = []
    real = house.hub.store.async_save

    async def counted(data: Any) -> None:
        writes.append(data)
        await real(data)

    monkeypatch.setattr(house.hub.store, "async_save", counted)
    await house.minutes(5)
    caplog.clear()
    assert len(house.sent(ON)) >= 3  # it does keep trying
    assert writes == []


# ------------------------------------------------------------------ life-04

ERRORS = [
    pytest.param(HomeAssistantError("busy"), id="known_control"),
    pytest.param(ConnectionError("connection lost"), id="raw"),
]


@pytest.mark.parametrize("error", ERRORS)
@pytest.mark.parametrize("how", ["unload", "shutdown"])
async def test_life_04_hand_back_tries_again_after_any_error(
    house: House, caplog: pytest.LogCaptureFixture, how: str, error: Exception
) -> None:
    """One lost connection while closing must not leave the battery charging."""
    await charging(house)
    assert house.entry
    left = [error]

    async def once(_call: ServiceCall) -> None:
        if left:
            raise left.pop()

    wrap(house, SELECT, once)
    house.calls.clear()
    if how == "unload":
        await house.hass.config_entries.async_unload(house.entry.entry_id)
    else:
        house.hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    caplog.clear()
    assert house.mode == NORMAL
    normal = (SELECT, {"entity_id": MODE, "option": NORMAL})
    assert house.sent(SELECT) == [normal, normal]  # the lost one and the good one


@pytest.mark.parametrize("error", ERRORS)
async def test_life_04_a_failed_hand_back_is_told(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """When every try fails, the owner is told to look at the battery."""
    await charging(house)
    assert house.entry

    async def never(_call: ServiceCall) -> None:
        raise error

    wrap(house, SELECT, never)
    house.calls.clear()
    await house.hass.config_entries.async_unload(house.entry.entry_id)
    caplog.clear()
    assert "hecs_hand_back" in notes(house.hass)
    assert len(house.sent(SELECT)) == 3
    assert house.entry.state is ConfigEntryState.NOT_LOADED


async def test_an_error_while_closing_does_not_lose_what_was_learned(
    house: House,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each step of closing runs, also after one that failed."""
    await charging(house)
    assert house.entry
    hub = house.hub

    async def broken() -> None:
        raise OSError("connection lost")

    monkeypatch.setattr(hub.guard, "async_close", broken)
    monkeypatch.setattr(hub.links, "async_close", broken)
    hub.lowest_soc = 12.5
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)
    caplog.clear()
    assert house.entry.state is ConfigEntryState.NOT_LOADED
    assert house.mode == NORMAL
    saved = hass_storage[f"hecs.{house.entry.entry_id}"]["data"]
    assert saved["lowest_soc"] == 12.5


async def test_an_unknown_error_from_the_inverter_does_not_stop_the_update(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """An order that failed in a new way is told, and the rest of the update runs."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()

    async def lost(_call: ServiceCall) -> None:
        raise ConnectionError("connection lost")

    wrap(house, SELECT, lost)
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(5)
    caplog.clear()
    assert house.hub.last_update_success
    assert house.hub.data.problems["inverter"].endswith("connection lost")


# ------------------------------------------------------------------ life-05


@pytest.mark.parametrize("error", ERRORS)
async def test_life_05_one_bad_switch_does_not_keep_the_rest_on(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Disabling frees the battery and the other loads when one switch fails."""
    await charging(house, await two_loads(house))
    for key in ("first", "second"):
        await house.call("hecs.run_load", device_id=device(house, key), minutes=300)
    await house.tick(2)
    assert house.hass.states.is_state(FIRST, "on")
    assert house.hass.states.is_state(SECOND, "on")

    async def broken(call: ServiceCall) -> None:
        if FIRST in targets(call):
            raise error

    wrap(house, OFF, broken)
    house.calls.clear()
    await disable(house)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    caplog.clear()
    second = house.hass.states.get(SECOND)
    assert second
    assert (house.mode, second.state) == (NORMAL, "off"), house.sent()
    assert house.sent(ON) == []
    # A disabled HECS sends nothing any more.
    house.calls.clear()
    await house.minutes(20)
    caplog.clear()
    assert house.sent() == []


async def test_one_bad_switch_does_not_stop_the_other_loads(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """While HECS runs, a switch that fails in an unknown way leaves the rest alone."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    await house.start(parts=await two_loads(house))
    await house.control()
    for key in ("first", "second"):
        await house.call("hecs.run_load", device_id=device(house, key), minutes=20)
    await house.tick(2)
    assert house.hass.states.is_state(FIRST, "on")
    assert house.hass.states.is_state(SECOND, "on")

    async def broken(call: ServiceCall) -> None:
        if FIRST in targets(call):
            raise ConnectionError("connection lost")

    wrap(house, OFF, broken)
    await house.minutes(25)
    caplog.clear()
    assert house.hass.states.is_state(FIRST, "on")
    assert house.hass.states.is_state(SECOND, "off")
    problem = house.hub.loads["first"].problem
    assert problem == "Could not switch it: connection lost"
    assert house.hub.last_update_success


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
