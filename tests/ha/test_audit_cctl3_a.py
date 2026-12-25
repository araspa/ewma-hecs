# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car nobody can start, and an export sensor next to a link."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.setup import async_setup_component

from custom_components.hecs.link import LinkError, Reading

from .common import TOU, House
from .test_car_timer import END, START
from .test_cars import CAR, Charger, begin, car
from .test_links import Pretend, direct, inverter

__all__ = ["car", "inverter"]  # fixtures

SOLD = "sensor.test_sold"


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
