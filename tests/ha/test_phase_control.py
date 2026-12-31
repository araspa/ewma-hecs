# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The phase limit from the meter to the charger. All numbers are made up.

A limit of 40 A with the usual margin gives a target of 37 A. The car is on L1
and takes up to 16 A there.
"""

from __future__ import annotations

from math import pi, sin
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.hecs.phase_control import FAULT, INFO

from .common import FLAT, GRID, House, at, part
from .test_cars import AMPS, CAR, SWITCH, Charger, begin, car, choose
from .test_phase_options import STEP, settings, site

__all__ = ["car", "site"]

SENSORS = {f"phase_current_{n}": f"sensor.meter_current_{n}" for n in (1, 2, 3)}
LIMIT = {**SENSORS, "phase_limit": 40}
ON = {**LIMIT, "phase_control": True}
CHARGER = {"supply_phase": 1, "max_amps": 16}


class Lines:
    """Three phase meters. L1 holds the car and whatever else is on."""

    def __init__(self, house: House, car: Charger, unit: str = "A") -> None:
        self.other = 10.0
        self.quiet = self.grid_lost = False
        report = house.report

        def both(seconds: float = 0.0) -> None:
            report(seconds)
            put = house.hass.states.async_set
            if self.grid_lost:
                put(GRID, "unavailable")
            if self.quiet:
                return
            amps = (self.other + car.kw() / 0.23, 5.0, 5.0)
            for entity, value in zip(SENSORS.values(), amps, strict=True):
                scaled = value * 1000 if unit == "mA" else value
                put(
                    entity,
                    f"{scaled:.3f}",
                    {"unit_of_measurement": unit},
                    force_update=True,
                )

        house.report = both


async def charging(house: House, options: dict[str, Any]) -> None:
    """A car charging now, at its full 16 A."""
    await begin(house, "2026-06-10T11:00", "now", options=options, **CHARGER)
    await house.minutes(5)


async def test_a_big_excess_lowers_the_car_and_it_comes_back(
    house: House, car: Charger
) -> None:
    lines = Lines(house, car)
    await charging(house, ON)
    assert car.on
    assert car.amps == 16
    lines.other = 31.0  # 47 A, over 125 per cent of the target
    await house.tick(2)
    assert car.on
    assert car.amps == 6
    assert "held at 6 A" in house.hub.data.problems[INFO]
    lines.other = 10.0
    await house.minutes(4)
    assert car.amps == 6
    await house.minutes(12)
    assert car.amps == 16
    assert INFO not in house.hub.data.problems


async def test_readings_in_milliamps(house: House, car: Charger) -> None:
    lines = Lines(house, car, "mA")
    await charging(house, ON)
    lines.other = 31.0
    await house.tick(2)
    assert car.amps == 6


async def test_no_room_pauses_the_charge_hecs_started(
    house: House, car: Charger
) -> None:
    lines = Lines(house, car)
    await charging(house, ON)
    lines.other = 45.0
    await house.tick(2)
    assert not car.on
    assert "is paused" in house.hub.data.problems[INFO]


async def test_old_readings_keep_the_lowest_current(house: House, car: Charger) -> None:
    lines = Lines(house, car)
    await charging(house, ON)
    lines.quiet = True
    await house.minutes(5)
    assert car.on
    assert car.amps == 6
    assert "no fresh current in amps for L1" in house.hub.data.problems[FAULT]


async def test_lost_power_meters_still_lower_the_car(
    house: House, car: Charger
) -> None:
    lines = Lines(house, car)
    await charging(house, ON)
    lines.grid_lost, lines.other = True, 31.0
    await house.minutes(10)
    assert car.on
    assert car.amps == 6


async def watched(house: House, car: Charger, extra: dict[str, Any]) -> None:
    """A charge started by hand, with HECS sending nothing."""
    lines = Lines(house, car)
    house.freezer.move_to(at("2026-06-10T11:00"))
    parts = [part("car", "car", "Test car", CAR | CHARGER)]
    await house.start({"plan": FLAT, **ON, **extra}, parts)
    await house.call("input_boolean.turn_on", SWITCH)
    await house.call("input_number.set_value", AMPS, value=16)
    house.calls.clear()
    lines.other = 45.0
    await house.minutes(10)


async def test_watch_only_only_says(house: House, car: Charger) -> None:
    await watched(house, car, {"watch_only": True})
    assert car.said() == []
    assert house.hub.data.problems[INFO].startswith("Watching only")


async def test_control_off_only_says(house: House, car: Charger) -> None:
    await watched(house, car, {})
    assert car.said() == []
    assert house.hub.data.problems[INFO].startswith("Control is off")


async def one_day(
    house: House, car: Charger, day: str, options: dict[str, Any]
) -> list[tuple[int, list[tuple[str, Any]]]]:
    """Sun by day, then Charge now in the evening, with L1 near its limit."""
    house.load = 0.5
    house.pv = 0.0
    car.soc, house.soc = 40.0, 100.0
    await house.call("input_boolean.turn_off", SWITCH)
    await house.call("input_number.set_value", AMPS, value=32)
    await begin(house, f"{day}T00:00", options=options, **CHARGER)
    house.calls.clear()
    said: list[tuple[int, list[tuple[str, Any]]]] = []
    for step in range(720):  # two minutes at a time
        hour = step / 30
        house.pv = 6.0 * max(sin((hour - 6) / 12 * pi), 0.0) if hour < 18 else 0.0
        if step == 540:
            await choose(house, "now")
        await house.tick(seconds=120)
        if car.said():
            said.append((step, car.said()))
            house.calls.clear()
    assert house.entry is not None
    await house.hass.config_entries.async_remove(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    return said


async def test_setting_off_sends_the_same_commands_all_day(
    house: House, car: Charger
) -> None:
    lines = Lines(house, car)
    lines.other = 31.0
    without = await one_day(house, car, "2026-06-10", {})
    off = await one_day(house, car, "2026-06-11", LIMIT)
    on = await one_day(house, car, "2026-06-12", ON)
    assert without
    assert off == without
    assert on != without


async def test_the_setting_needs_a_limit_above_the_margin(
    hass: HomeAssistant, site: Any
) -> None:
    hass.states.async_set("sensor.clamp", "0", {"unit_of_measurement": "A"})
    walk = await settings(hass, site)
    await walk.choose("init", STEP)
    for limit in (None, 3):
        await walk.answer(
            STEP,
            phase_current_1="sensor.clamp",
            phase_limit=limit,
            phase_control=True,
        )
        assert walk.errors == {"phase_control": "phase_control"}
    await walk.answer(STEP, phase_limit=40, phase_control=True, phase_margin=5)
    assert site.options["phase_control"] is True
    assert site.options["phase_margin"] == 5
    walk = await settings(hass, site)
    await walk.choose("init", STEP)
    await walk.answer(STEP, phase_control=False)
    assert "phase_control" not in site.options
