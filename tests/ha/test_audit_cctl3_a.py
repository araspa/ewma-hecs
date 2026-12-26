# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car nobody can start, an export sensor next to a link, and a hold in the sun."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.setup import async_setup_component

from custom_components.hecs.link import LinkError, Reading

from .common import FLAT, TOU, House
from .test_car_timer import END, START
from .test_cars import CAR, Charger, begin, car
from .test_links import Pretend, direct, inverter

__all__ = ["car", "inverter"]  # fixtures

SOLD = "sensor.test_sold"
EMS = "input_select.ems"
COMMAND = "input_select.command"
NORMAL = "Self-consumption mode (default)"
FORCED = "Forced mode"
STOP = "Stop (default)"
SUNGROW: dict[str, Any] = {
    "inverter": "sungrow",
    "inverter_roles": {
        "ems_mode": EMS,
        "command": COMMAND,
        "power": "input_number.power",
    },
    "arrays": [{"name": "Roof", "kwp": 10.0, "tilt": 20.0, "azimuth": 0.0}],
}
# The command already says stop, so only the mode has to change.
HOLD_ORDER = [(EMS, FORCED)]
NORMAL_ORDER = [(EMS, NORMAL)]


# ------------------------------------------------- a car that lost its charger


async def rewire(house: House, **data: Any) -> None:
    """Change the car's entities in its settings, as a person would."""
    assert house.entry
    house.hass.config_entries.async_update_subentry(
        house.entry, house.entry.subentries["car"], data={**CAR, **data}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)


async def test_lead_44_no_power_is_booked_for_a_car_nobody_can_start(
    house: House, car: Charger
) -> None:
    """The plan books no power for a car that HECS can neither start nor time."""
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU)
    await house.minutes(2)
    # The car is at 50 % of 60 kWh, so there is much more than 10 kWh to book.
    assert sum(house.hub.bookings["car"].slots.values()) > 10
    await rewire(house, switch="", current="")
    # The mode picker is gone, so the owner could not change it.
    assert house.state("select", "car_car_mode") == "unavailable"
    house.calls.clear()
    await house.minutes(5)
    assert "car" not in house.hub.bookings
    assert house.written() == []


async def test_lead_44_a_car_with_only_a_timer_keeps_its_booking(
    house: House, car: Charger
) -> None:
    """The booked time goes into the car's own timer, so it stays in the plan."""
    clock = {"has_time": True, "has_date": False, "initial": "22:00"}
    assert await async_setup_component(
        house.hass,
        "input_datetime",
        {"input_datetime": {"test_timer_start": clock, "test_timer_end": clock}},
    )
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU)
    await rewire(house, switch="", current="", timer_start=START, timer_end=END)
    assert sum(house.hub.bookings["car"].slots.values()) > 10


# --------------------------------------------- an export sensor next to a link


def sell(house: House, state: str) -> None:
    """The owner's own export sensor."""
    house.hass.states.async_set(
        SOLD,
        state,
        {"unit_of_measurement": "kW", "device_class": "power"},
        force_update=True,
    )


@pytest.mark.parametrize(("link", "bought"), [(0.0, 0.0), (0.7, 0.7), (-0.5, 0.0)])
async def test_lead_94_the_export_sensor_the_owner_chose_is_used(
    house: House, inverter: Pretend, link: float, bought: float
) -> None:
    """A sensor the owner picked is used before the inverter's own value."""
    inverter.reading = Reading(pv=4.0, grid=link, battery=1.0, soc=60.0, load=None)
    sell(house, "2.0")
    await house.start(direct(grid_layout="split", grid_export=[SOLD]))
    m = house.hub.data.meters
    # The sensor says 2 kW goes out. Only the import comes from the inverter.
    assert (m.grid_in, m.grid_out) == (bought, 2.0)


async def test_lead_94_an_export_sensor_without_a_value_is_unknown(
    house: House, inverter: Pretend
) -> None:
    """An unknown reading never becomes zero, nor quietly another meter's value."""
    sell(house, "unavailable")
    await house.start(direct(grid_layout="split", grid_export=[SOLD]))
    m = house.hub.data.meters
    assert m.grid_out is None
    assert not m.ok


async def test_lead_94_a_silent_link_gives_no_import(
    house: House, inverter: Pretend
) -> None:
    """Without an answer from the inverter the import is unknown, not zero."""
    sell(house, "2.0")
    await house.start(direct(grid_layout="split", grid_export=[SOLD]))
    inverter.reading = LinkError("nobody there")
    sell(house, "2.0")
    await house.tick(2)
    assert house.hub.data.meters.grid_in is None


@pytest.mark.parametrize(
    "options",
    [
        {"grid_layout": "split"},
        {"grid_layout": "net", "grid_export": [SOLD]},  # left over from before
    ],
)
async def test_lead_94_without_a_chosen_sensor_the_link_is_used(
    house: House, inverter: Pretend, options: dict[str, Any]
) -> None:
    """The inverter's own value counts when no sensor is in use."""
    inverter.reading = Reading(pv=4.0, grid=-0.5, battery=1.0, soc=60.0, load=None)
    sell(house, "2.0")
    await house.start(direct(**options))
    m = house.hub.data.meters
    assert (m.grid_in, m.grid_out) == (0.0, 0.5)


# ---------------------------------------------------- a hold with sun to spare


@pytest.fixture
async def sungrow(house: House) -> None:
    """An inverter whose battery neither charges nor discharges in a hold."""
    hass = house.hass
    assert await async_setup_component(
        hass,
        "input_select",
        {
            "input_select": {
                "ems": {"options": [NORMAL, FORCED], "initial": NORMAL},
                "command": {
                    "options": [STOP, "Forced charge", "Forced discharge"],
                    "initial": STOP,
                },
            }
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.states.async_set(
        "input_number.power",
        "0",
        {"unit_of_measurement": "W", "min": 0, "max": 10000, "step": 10},
    )
    normal = house._battery_kw

    def battery_kw(load: float) -> float:
        if hass.states.is_state(EMS, FORCED) and hass.states.is_state(COMMAND, STOP):
            return 0.0
        return normal(load)

    house._battery_kw = battery_kw  # type: ignore[method-assign]


def orders(house: House) -> list[tuple[str, str]]:
    """What the inverter was told, in order."""
    return [
        (data["entity_id"], data["option"])
        for name, data in house.calls
        if name == "input_select.select_option"
    ]


async def buying(house: House, car: Charger) -> None:
    """Charge now at 16 A: 3.68 kW, whatever it costs."""
    house.soc, house.pv, house.load = 50, 8.0, 0.5
    await begin(
        house, "2026-06-10T10:00", "now", plan=FLAT, options=SUNGROW, max_amps=16
    )
    await house.minutes(3)
    assert car.on
    assert car.kw() == pytest.approx(3.68)


@pytest.mark.usefixtures("sungrow")
async def test_lead_100_spare_sun_fills_the_battery_while_a_car_charges(
    house: House, car: Charger
) -> None:
    """A hold is for times with little spare sun, also when a car buys power."""
    await buying(house, car)
    await house.minutes(20)
    # 8.0 - 0.5 - 3.68 = 3.82 kW of sun is left. Nothing has to be held back.
    assert orders(house) == []
    assert house.hub.data.meters.batt_in == pytest.approx(3.82, abs=0.01)
    assert house.hub.data.meters.grid_out == pytest.approx(0.0, abs=0.01)


@pytest.mark.usefixtures("sungrow")
async def test_lead_100_the_battery_is_held_once_the_sun_falls_short(
    house: House, car: Charger
) -> None:
    """The battery never runs the car: a cloud brings the hold back at once."""
    await buying(house, car)
    house.calls.clear()
    house.pv = 3.0  # the car takes 0.5 + 3.68 - 3.0 = 1.18 kW from elsewhere
    await house.tick(2)
    assert orders(house) == HOLD_ORDER
    house.calls.clear()
    house.pv = 8.0
    await house.minutes(3)
    assert orders(house) == []  # not back and forth with every cloud
    await house.minutes(3)
    assert orders(house) == NORMAL_ORDER
    assert house.hub.data.meters.batt_in == pytest.approx(3.82, abs=0.01)
