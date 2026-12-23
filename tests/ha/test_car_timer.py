# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car HECS cannot start or stop: the booked cheap time goes into its timer."""

from __future__ import annotations

from datetime import time, timedelta
from typing import Any

import pytest
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.planner import Booking, Slot

from .common import TOU, House, at, part
from .test_cars import CAR, TRACKER, Charger, begin, choose

START = "input_datetime.test_timer_start"
END = "input_datetime.test_timer_end"
TIMER = {"switch": "", "current": "", "timer_start": START, "timer_end": END}


@pytest.fixture
async def car(house: House) -> Charger:
    """A car with only a timer. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    clock = {"has_time": True, "has_date": False, "initial": "22:00"}
    assert await async_setup_component(
        house.hass,
        "input_datetime",
        {"input_datetime": {"test_timer_start": clock, "test_timer_end": clock}},
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    return charger


def writes(house: House) -> list[tuple[str, str]]:
    return [
        (data["entity_id"], data["time"])
        for name, data in house.calls
        if name == "input_datetime.set_datetime"
    ]


async def test_the_booked_time_is_written(house: House, car: Charger) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.minutes(2)
    written = dict(writes(house))
    assert set(written) == {START, END}
    start, end = (time.fromisoformat(written[k]) for k in (START, END))
    assert time(0, 0) <= start < end <= time(7, 0)
    assert house.state("sensor", "car_car_status") == "Using the car's own timer"
    assert car.said() == []  # nothing else is touched
    count = len(writes(house))
    await house.minutes(60)
    assert len(writes(house)) == count  # the timer already says so


@pytest.mark.parametrize("interruption", ["departure", "manual_start"])
async def test_timer_rechecks_permission(
    house: House, car: Charger, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    """An existing booking must not bypass a change midway through a pair."""
    car.soc = 70
    house.hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T18:00", plan=TOU, tracker=TRACKER, **TIMER)
    care = house.hub.care
    send = care._send

    async def leave(*args: Any) -> bool:
        result = await send(*args)
        if interruption == "departure":
            house.hass.states.async_set(TRACKER, "not_home")
        else:
            car.stuck_on = True
            house.hass.states.async_set(
                CAR["power"], "2300", {"unit_of_measurement": "W"}
            )
        return result

    monkeypatch.setattr(care, "_send", leave)
    await choose(house, "smart")
    await house.minutes(2)
    assert [entity for entity, _ in writes(house)] == [START]
    if interruption == "departure":
        assert "car" not in house.hub.bookings
    else:
        assert house.hub.cars["car"].timer.hands_off


async def test_watch_only_never_writes(house: House, car: Charger) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.control(False)
    house.calls.clear()
    await house.minutes(40)
    assert writes(house) == []


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("unavailable", None),
        (None, "unknown"),
        ("unknown", None),
        (None, "unavailable"),
        ("unavailable", "unknown"),
    ],
)
async def test_a_sleeping_car_is_not_woken(
    house: House, car: Charger, start: str | None, end: str | None
) -> None:
    """An unknown timer reading at either end: nothing is written, ever."""
    car.soc = 70
    for entity_id, value in ((START, start), (END, end)):
        if value is not None:
            house.hass.states.async_set(entity_id, value)
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.minutes(70)
    assert writes(house) == []


async def test_a_missing_timer_is_not_written(house: House, car: Charger) -> None:
    """A timer entity that is gone is unknown too."""
    car.soc = 70
    await begin(
        house,
        "2026-06-10T18:00",
        "smart",
        plan=TOU,
        **{**TIMER, "timer_end": "input_datetime.not_there"},
    )
    await house.minutes(40)
    assert writes(house) == []


async def test_not_while_unplugged(house: House, car: Charger) -> None:
    car.soc = 70
    car.plugged = False
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.minutes(5)
    assert writes(house) == []


async def test_watch_only_setting_never_writes(house: House, car: Charger) -> None:
    """Watch only in the house settings: the timer is left as it is."""
    car.soc = 70
    house.freezer.move_to(at("2026-06-10T18:00"))
    data = {**CAR, **TIMER}
    await house.start(
        {"plan": TOU, "watch_only": True}, [part("car", "car", "Test car", data)]
    )
    await choose(house, "smart")
    await house.minutes(40)
    assert writes(house) == []


async def test_never_while_charging(house: House, car: Charger) -> None:
    car.soc = 70
    car.stuck_on = True  # the car charges on its own
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.minutes(5)
    assert writes(house) == []


async def test_only_in_smart(house: House, car: Charger) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", "cheap", plan=TOU, **TIMER)
    await house.minutes(5)
    assert writes(house) == []


async def test_a_car_without_a_timer_has_no_modes(house: House, car: Charger) -> None:
    """As before: a car that cannot be controlled only gets watched."""
    car.soc = 70
    await begin(house, "2026-06-10T18:00", plan=TOU, switch="", current="")
    await house.minutes(5)
    assert writes(house) == []
    with pytest.raises(AssertionError):
        house.entity("select", "car_car_mode")


async def test_timer_uses_first_contiguous_booking_only(
    house: House, car: Charger
) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", plan=TOU, **TIMER)
    hub = house.hub
    vehicle = hub.cars["car"]
    vehicle.mode = "smart"
    here = dt_util.now()
    start = here.replace(hour=20, minute=0, second=0, microsecond=0)
    hub.slots = [
        Slot(start + timedelta(hours=i), 1, 0, 0, rate, 0)
        for i, rate in enumerate((0.1, 0.5, 0.1))
    ]
    hub.bookings["car"] = Booking("car", {0: 7.36, 2: 7.36}, 0, 0)
    await hub.care._timer(here.timestamp(), here, vehicle, True)
    assert writes(house) == [(START, "20:00:00"), (END, "21:00:00")]


@pytest.mark.parametrize("failed", [START, END])
async def test_timer_failed_pair_is_checked_before_retry(
    house: House, car: Charger, monkeypatch: pytest.MonkeyPatch, failed: str
) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", plan=TOU, **TIMER)
    care = house.hub.care
    send = care._send
    calls = []

    async def refuse_once(*args: Any) -> bool:
        calls.append(args[-1]["entity_id"])
        if calls.count(failed) == 1 and calls[-1] == failed:
            return False
        return await send(*args)

    monkeypatch.setattr(care, "_send", refuse_once)
    await choose(house, "smart")
    await house.minutes(1)
    assert calls == ([START] if failed == START else [START, END, START])
    assert all(house.hass.states.is_state(e, "22:00:00") for e in (START, END))
    await house.minutes(3)
    assert calls[-2:] == [START, END]
    assert all(not house.hass.states.is_state(e, "22:00:00") for e in (START, END))


async def test_manual_timer_edit_wins_after_reload(house: House, car: Charger) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, **TIMER)
    await house.minutes(2)
    assert writes(house)
    await house.call("input_datetime.set_datetime", START, time="08:00:00")
    house.calls.clear()
    await house.minutes(1)
    assert house.hub.cars["car"].timer.hands_off
    assert house.entry
    await house.hub.async_save()
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.minutes(35)
    assert writes(house) == []
    assert house.hass.states.is_state(START, "08:00:00")
