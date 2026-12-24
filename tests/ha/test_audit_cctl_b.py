# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cars: one reading that goes missing while HECS charges the car."""

from __future__ import annotations

from typing import Any

import pytest

from .common import GRID, TOU, House
from .test_alerts import Phone, want
from .test_audit_ev_b import PLACE, Wallbox
from .test_cars import LEVEL, PLUG, POWER, Charger, begin, choose

START = [("amps", 32.0), ("on", None)]
STOP = [("off", None)]


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.fixture
def phone(house: House) -> Phone:
    """A phone."""
    return Phone(house.hass)


def mode(house: House) -> str:
    """The mode the owner sees."""
    return house.state("select", "car_car_mode")


async def charge_now(house: House, box: Charger) -> None:
    """A smart car at 40 %, asked to charge now at 20:00 at the dearest price."""
    box.soc = 40
    await begin(house, "2026-06-10T20:00", "smart", plan=TOU)
    await choose(house, "now")
    await house.minutes(3)
    assert box.said() == START
    house.calls.clear()


# ------------------------------------------------------------------------- ev-04


@pytest.mark.parametrize(
    ("entity", "calls"),
    [
        # Without a known place or cable HECS sends nothing, and the charge runs on.
        (PLACE, []),
        (PLUG, []),
        # A car with a level sensor is not charged blind: a stop, then a new start.
        (LEVEL, STOP + START),
    ],
)
async def test_ev_04_one_missing_reading_does_not_end_charge_now(
    house: House, box: Wallbox, entity: str, calls: list[tuple[str, Any]]
) -> None:
    """Charge now stays selected through a gap of one update, and goes on after it."""
    await charge_now(house, box)
    box.missing = (entity,)
    await house.tick()
    box.missing = ()
    await house.minutes(10)
    assert mode(house) == "now"
    assert box.on
    assert house.hub.cars["car"].control.ours
    assert box.said() == calls


async def test_ev_04_a_missing_power_report_still_stops_the_charge(
    house: House, box: Wallbox
) -> None:
    """The charge stops and stays blocked. Pulling the cable ends the request."""
    await charge_now(house, box)
    box.missing = (POWER,)
    await house.tick()
    box.missing = ()
    await house.minutes(10)
    assert box.said() == STOP
    assert mode(house) == "now"
    box.plugged = False
    await house.minutes(1)
    assert mode(house) == "smart"
    box.plugged = True
    await house.minutes(10)
    assert box.said() == STOP


@pytest.mark.parametrize(
    ("gone", "calls"),
    [
        # CONTRIBUTING.md, "Only turn off what HECS turned on": HECS switched this
        # charger on, so with the cable out at home it switches it off, once. Meant by
        # fb552ca "Turn our charger switch off when the car is unplugged at home"
        # (ev-03) and wanted by its test in test_audit_ev_b.py.
        ("cable", STOP),
        ("car", []),
    ],
)
async def test_ev_04_pulling_the_cable_or_driving_off_ends_charge_now(
    house: House, box: Wallbox, gone: str, calls: list[tuple[str, Any]]
) -> None:
    """A car that is known to be unplugged or away goes back to its old mode."""
    await charge_now(house, box)
    if gone == "cable":
        box.plugged = False
    else:
        box.place = "not_home"
    await house.minutes(5)
    assert mode(house) == "smart"
    assert box.said() == calls


async def test_ev_04_no_command_while_the_car_may_be_elsewhere(
    house: House, box: Wallbox
) -> None:
    """The kept request sends nothing for as long as the place is not known."""
    await charge_now(house, box)
    box.missing = (PLACE,)
    await house.minutes(20)
    assert mode(house) == "now"
    assert box.said() == []


async def test_ev_04_unknown_power_is_stopped_without_house_meters_too(
    house: House, box: Wallbox
) -> None:
    """Charge now goes on without the house meters, but not without its own power."""
    await charge_now(house, box)
    box.missing = (GRID,)
    await house.minutes(10)
    assert box.on
    assert box.said() == []
    box.missing = (GRID, POWER)
    await house.minutes(2)
    assert not box.on
    assert box.said() == STOP


# ------------------------------------------------------------------------- ev-10


async def booked_night(house: House, box: Charger) -> None:
    """A smart car at 50 % charges on cheap power, to be at 80 % by 07:00."""
    await begin(
        house, "2026-06-11T00:02", "smart", plan=TOU, options=want("health", "car")
    )
    await house.minutes(6)
    assert box.said() == START
    house.calls.clear()


async def test_ev_10_a_blocked_charge_is_told(
    house: House, box: Wallbox, phone: Phone
) -> None:
    """Only a person can clear a power fault, so Health and a message say so.

    From 50 % to 80 % of 60 kWh is 18 kWh, 20 kWh with a tenth lost. Six and a
    half minutes at 7.36 kW are 0.8 kWh of that, so about 19 kWh are missing.
    """
    await booked_night(house, box)
    box.missing = (POWER,)
    await house.tick()
    box.missing = ()
    await house.minutes(10)
    assert box.said() == STOP
    assert "Test car: charging is blocked" in house.state("sensor", "health")
    assert house.state("binary_sensor", "problem") == "on"
    assert house.hub.cars["car"].short_kwh == pytest.approx(19.2, abs=0.2)
    assert phone.got == ["Test car will be about 19 kWh short by 07:00."]
    await house.minutes(30)
    assert len(phone.got) == 2
    assert "unplug the car and plug it in again" in phone.got[1]
    box.plugged = False
    await house.minutes(1)
    assert house.state("sensor", "health") == "All good"
    assert house.hub.cars["car"].short_kwh == 0
    assert box.said() == STOP


async def test_ev_10_a_charge_that_runs_is_not_reported(
    house: House, box: Wallbox, phone: Phone
) -> None:
    """With every report there, the same night has no Health entry and no message."""
    await booked_night(house, box)
    await house.minutes(41)
    assert box.on
    assert box.said() == []
    assert house.state("binary_sensor", "problem") == "off"
    assert house.hub.cars["car"].short_kwh == 0
    assert phone.got == []
