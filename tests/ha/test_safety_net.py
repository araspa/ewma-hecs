# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What happens to the battery, cars and loads when HECS itself is in trouble."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util.file import WriteError

from custom_components.hecs import coordinator
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE
from custom_components.hecs.inverters import InverterError

from .common import CHARGING, FLAT, FRONIUS, MODE, NORMAL, SOLAR, House, hours
from .test_loads import PUMP, add_pump, device, pump


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


async def charging(house: House, parts: list[Any] | None = None) -> None:
    """A house that charges its battery because somebody asked."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT}, parts)
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(5)
    assert house.mode == CHARGING


async def test_a_fault_of_our_own_lets_everything_go(
    house: House, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A bug may stop HECS, but never leave the battery charging."""
    await add_pump(house)
    await charging(house, [pump()])
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick(2)
    assert house.hass.states.is_state(PUMP, "on")

    def broken(*_args: Any) -> None:
        raise RuntimeError("a bug")

    with monkeypatch.context() as patch:
        patch.setattr(house.hub, "_health", broken)
        await house.minutes(3)
        assert house.mode == CHARGING  # one hiccup is not a reason to let go
        await house.minutes(4)
        assert house.mode == NORMAL
        assert not house.hub.battery.owned
        # Said once, not every half minute.
        house.calls.clear()
        await house.minutes(10)
        assert house.sent("input_select.select_option") == []
    await house.minutes(5)
    assert house.mode == CHARGING  # and it picks up where it was
    caplog.clear()


async def test_a_hang_is_cut_short(
    house: House, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Something that never answers must not freeze the loop."""
    await charging(house)
    monkeypatch.setattr(coordinator, "TICK_WITHIN_S", 0)
    never = asyncio.Event()
    monkeypatch.setattr(house.hub.links, "async_read", never.wait)
    await house.minutes(8)
    assert house.mode == NORMAL
    caplog.clear()


async def test_an_inverter_that_hangs_is_a_problem_not_a_crash(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    await charging(house)
    monkeypatch.setattr(coordinator, "SEND_WITHIN_S", 0)
    never = asyncio.Event()

    async def stuck(*_args: Any) -> None:
        await never.wait()

    with monkeypatch.context() as patch:
        patch.setattr(house.hub.inverter, "send", stuck)
        await house.call("hecs.back_to_auto")
        await house.tick()
        told = "The inverter did not take the order: it took too long"
        assert house.hub.battery.problem == told
        assert house.hub.last_update_success
    monkeypatch.setattr(coordinator, "SEND_WITHIN_S", 60.0)
    await house.minutes(3)
    assert house.mode == NORMAL


async def test_a_forecaster_with_a_bug_is_only_a_problem(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    await house.start()

    async def broken() -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(house.hub.forecasts, "_refresh_open_meteo", broken)
    house.hub.forecasts.fetched_at = 0.0
    await house.tick()
    assert "RuntimeError" in house.hub.forecasts.problems["open_meteo"]
    assert house.hub.last_update_success


async def test_closing_tries_more_than_once(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    await charging(house)
    real, tries = house.hub.inverter.send, 0

    async def shaky(*args: Any) -> None:
        nonlocal tries
        tries += 1
        if tries < 3:
            raise InverterError("busy")
        await real(*args)

    monkeypatch.setattr(house.hub.inverter, "send", shaky)
    assert house.entry
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)
    assert tries == 3
    assert house.mode == NORMAL


async def test_a_battery_that_stays_behind_is_told(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    await charging(house)

    async def dead(*_args: Any) -> None:
        raise InverterError("no answer")

    monkeypatch.setattr(house.hub.inverter, "send", dead)
    assert house.entry
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)
    notes = house.hass.data["persistent_notification"]
    assert "no answer" in notes["hecs_hand_back"]["message"]
    # Back again: the note goes, and the battery is still known to be ours.
    assert await house.hass.config_entries.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert "hecs_hand_back" not in notes
    await house.minutes(10)
    assert house.hub.battery.mode in (SELF_USE, HOLD, CHARGE)


async def running_pump(house: House) -> None:
    await add_pump(house)
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick(2)
    assert house.hass.states.is_state(PUMP, "on")


async def test_a_reload_leaves_the_pump_running(house: House) -> None:
    await running_pump(house)
    assert house.entry
    assert await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.tick(2)
    assert house.hass.states.is_state(PUMP, "on")
    assert house.hub.loads["pump"].control.ours


async def test_disabling_stops_the_pump(house: House) -> None:
    await running_pump(house)
    assert house.entry
    await house.hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, ConfigEntryDisabler.USER
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry.state is ConfigEntryState.NOT_LOADED
    assert house.hass.states.is_state(PUMP, "off")


async def test_removing_stops_the_pump(house: House) -> None:
    await running_pump(house)
    assert house.entry
    await house.hass.config_entries.async_remove(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hass.states.is_state(PUMP, "off")


async def test_control_off_ends_a_run_somebody_asked_for(house: House) -> None:
    await running_pump(house)
    await house.call("switch.turn_off", house.entity("switch", "control"))
    await house.tick(2)
    assert house.hass.states.is_state(PUMP, "off")
    # And it does not come back by itself.
    await house.control()
    await house.minutes(3)
    assert house.hass.states.is_state(PUMP, "off")


async def test_control_off_also_works_without_meters(house: House) -> None:
    await add_pump(house)
    await charging(house, [pump()])
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.tick(2)
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        house.hass.states.async_set(SOLAR, "unavailable")

    house.report = lost  # type: ignore[method-assign]
    await house.tick()
    await house.call("switch.turn_off", house.entity("switch", "control"))
    await house.tick(2)
    assert house.mode == NORMAL
    assert house.hass.states.is_state(PUMP, "off")


@pytest.mark.parametrize(
    "settings",
    [
        {"control": True, "reserve": "x", "storm": None},
        {"control": True, "cars": [], "loads": 3},
        {"control": True, "cars": {"car": ["smart", "x", "25:99"]}},
        {"control": True, "cars": {"car": ["smart"]}, "reserve": [1]},
    ],
)
async def test_damaged_settings_do_not_stop_the_start(
    house: House, hass_storage: dict[str, Any], settings: dict[str, Any]
) -> None:
    entry = await house.start()
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key]["data"]["settings"] = settings
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert 5 <= house.hub.reserve_soc <= 100


@pytest.mark.parametrize("price", ["nan", "inf", "-inf"])
async def test_a_price_is_a_number(house: House, price: str) -> None:
    await house.start()
    # The action's own check refuses it. A crash that happens to say "number"
    # is not a refusal.
    with pytest.raises(vol.Invalid, match=r"expected a normal number .*'price'"):
        await house.call("hecs.set_event", price=price, hours=1)


async def test_half_hour_time_zones(hass: HomeAssistant) -> None:
    """In Adelaide a UTC hour covers two halves of the clock's hours."""
    await hass.config.async_update(time_zone="Australia/Adelaide")
    start = 1780934400  # 2026-06-08 16:00 UTC, 01:30 in the morning there
    rows = [HourRow(start), HourRow(start + 3600)]
    found = coordinator.by_clock_hour(rows, [1.0, 3.0])
    assert found == {1: 1.0, 2: 2.0, 3: 3.0}
    await hass.config.async_update(time_zone="Australia/Brisbane")
    assert coordinator.by_clock_hour(rows, [1.0, 3.0]) == {2: 1.0, 3: 3.0}


def modes_sent(house: House) -> list[str]:
    """Every mode that anyone told the inverter to take, in order."""
    return [c[1]["option"] for c in house.sent("input_select.select_option")]


async def test_a_power_cut_while_an_order_is_on_its_way(
    house: House, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What HECS takes is on disk before the order goes, so it is given back."""
    await house.add_inverter()
    entry = await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    key = f"{DOMAIN}.{entry.entry_id}"
    real = house.hub.inverter.send
    disk: list[dict[str, Any]] = []  # what a power cut during the order leaves

    async def on_its_way(*args: Any) -> None:
        if not disk:
            disk.append(deepcopy(hass_storage[key]))
        await real(*args)

    monkeypatch.setattr(house.hub.inverter, "send", on_its_way)
    await house.call("hecs.charge_battery", target=95, power=3, hours=1)
    await house.minutes(3)
    assert house.mode == CHARGING

    async def dead(*_args: Any) -> None:
        raise InverterError("no power")

    monkeypatch.setattr(house.hub.inverter, "send", dead)  # nothing more leaves
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    hass_storage[key] = disk[0]
    # The power is back long after the hour that was asked for.
    house.freezer.tick(hours(11))
    house.report()
    house.calls.clear()
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(10)
    assert modes_sent(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_closing_while_an_order_is_on_its_way(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An order that lands late never lands after the battery was given back."""
    await house.add_inverter()
    entry = await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(3)
    real = house.hub.inverter.send
    leaving, arrive = asyncio.Event(), asyncio.Event()

    async def slow(request: Any, *args: Any) -> None:
        if request.mode == CHARGE:
            leaving.set()
            await arrive.wait()
        await real(request, *args)

    async def turns() -> None:
        # Let the other tasks run as far as they can, worker threads included.
        for _ in range(100):
            await house.hass.async_add_executor_job(int)
            await asyncio.sleep(0)

    monkeypatch.setattr(house.hub.inverter, "send", slow)
    asking = asyncio.create_task(
        house.hass.services.async_call(
            DOMAIN, "charge_battery", {"target": 95, "power": 3}, blocking=True
        )
    )
    await leaving.wait()
    closing = asyncio.create_task(
        house.hass.config_entries.async_unload(entry.entry_id)
    )
    await turns()
    arrive.set()
    await asking
    assert await closing
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert modes_sent(house) == [CHARGING, NORMAL]
    assert house.mode == NORMAL


async def test_a_disk_that_fails_does_not_keep_the_battery(
    house: House, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed write of the saved state never stops the battery being given back."""
    await charging(house)

    async def full(*_args: Any) -> None:
        raise WriteError("No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(house.hub.store, "_async_write_data", full)
        house.calls.clear()
        await house.call("hecs.back_to_auto")
        await house.minutes(3)
        assert modes_sent(house) == [NORMAL]
        assert house.mode == NORMAL
        assert house.hub.last_update_success
    assert "No space left on device" in caplog.text
    caplog.clear()


async def test_an_automation_that_keeps_writing_back(house: House) -> None:
    """HECS does not trade orders with an automation every update, and says so."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(3)
    house.calls.clear()
    await house.call("hecs.charge_battery", target=95, power=3, hours=1)
    for _ in range(40):  # 20 minutes, one update each half minute
        if house.mode == CHARGING:
            await house.call("input_select.select_option", MODE, option=NORMAL)
        await house.tick()
    # HECS asks at 0, 1, 2, 3 and 4 minutes, then gives up hurrying and asks
    # once more ten minutes after the fifth, at 14 minutes. The next would be at
    # 24 minutes.
    # Each of those six orders is written back by the automation.
    assert modes_sent(house) == [CHARGING, NORMAL] * 6
    assert house.hub.battery.problem == "The battery did not charge when asked"


async def test_requests_end_on_time_as_the_clocks_go_back(house: House) -> None:
    """An hour asked for is an hour, in Adelaide on the night clocks go back."""
    await house.hass.config.async_update(time_zone="Australia/Adelaide")
    # 02:30 on 5 April 2026, before 03:00 turns back into 02:00.
    house.freezer.move_to("2026-04-04T16:00:00+00:00")
    await add_pump(house)
    await charging_for_an_hour(house)
    await house.minutes(53)  # 58 minutes after the request
    assert house.mode == CHARGING
    assert house.hass.states.is_state(PUMP, "on")
    await house.minutes(4)  # 62 minutes: the clock shows 02:32 for the second time
    assert house.mode == NORMAL
    assert house.hass.states.is_state(PUMP, "off")


async def charging_for_an_hour(house: House) -> None:
    """A battery and a pump that somebody asked for, for one hour."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT}, [pump()])
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=1)
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(5)
    assert house.mode == CHARGING
    assert house.hass.states.is_state(PUMP, "on")


async def test_custom_action_that_never_ends(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing does not wait forever for an inverter that hangs."""
    await charging(house)
    monkeypatch.setattr(coordinator, "SEND_WITHIN_S", 0)

    async def forever(_call: ServiceCall) -> None:
        await asyncio.Event().wait()

    house.hass.services.async_register("input_select", "select_option", forever)
    assert house.entry
    assert await house.hass.config_entries.async_unload(house.entry.entry_id)
    assert "hecs_hand_back" in house.hass.data["persistent_notification"]
