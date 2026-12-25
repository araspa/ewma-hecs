# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car nobody can start or time."""

from __future__ import annotations

from typing import Any

from homeassistant.setup import async_setup_component

from .common import TOU, House
from .test_car_timer import END, START
from .test_cars import CAR, Charger, begin, car

__all__ = ["car"]  # a fixture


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
