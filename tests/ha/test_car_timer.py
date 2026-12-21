# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car HECS cannot start or stop: the booked cheap time goes into its timer."""

from __future__ import annotations

from datetime import time
from typing import Any

import pytest
from homeassistant.setup import async_setup_component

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


async def test_tracked_timer_rechecks_location(
    house: House, car: Charger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing booking must not write away, even midway through a pair."""
    car.soc = 70
    house.hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T18:00", plan=TOU, tracker=TRACKER, **TIMER)
    care = house.hub.care
    send = care._send

    async def leave(*args: Any) -> bool:
        result = await send(*args)
        house.hass.states.async_set(TRACKER, "not_home")
        return result

    monkeypatch.setattr(care, "_send", leave)
    await choose(house, "smart")
    await house.minutes(2)
    assert [entity for entity, _ in writes(house)] == [START]
    assert "car" not in house.hub.bookings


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
