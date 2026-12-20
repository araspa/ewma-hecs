# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Two limits for a car (grid and target), and starting on part sun."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from .common import FLAT, SOC, TOU, House, at, part
from .test_cars import CAR, Charger, begin


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


async def test_the_grid_limit_starts_at_100(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T20:00")
    assert house.state("number", "car_grid_limit") == "100.0"
    assert house.hub.cars["car"].grid_soc == 100


async def test_cheap_stops_at_the_grid_limit(house: House, car: Charger) -> None:
    car.soc = 65
    await begin(house, "2026-06-10T23:00", "cheap", plan=TOU, grid_soc=60)
    await house.jump(at("2026-06-11T00:02"))
    await house.minutes(3)
    assert not car.on
    assert car.said() == []


async def test_smart_books_only_to_the_grid_limit(house: House, car: Charger) -> None:
    car.soc = 70
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU)
    await house.call(
        "number.set_value", house.entity("number", "car_grid_limit"), value=70
    )
    await house.minutes(2)
    assert house.state("sensor", "car_next_start") == "unknown"
    await house.jump(at("2026-06-11T00:02"))
    await house.minutes(5)
    assert not car.on


async def test_smart_books_up_to_the_grid_limit(house: House, car: Charger) -> None:
    car.soc = 50
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU, grid_soc=60)
    await house.minutes(2)
    assert house.state("sensor", "car_next_start") != "unknown"
    await house.jump(at("2026-06-10T23:55"))
    await house.tick(150, seconds=120)
    assert 59 <= car.soc < 66  # filled to the grid limit, not to 80


async def test_the_grid_limit_survives_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T20:00")
    await house.call(
        "number.set_value", house.entity("number", "car_grid_limit"), value=60
    )
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("number", "car_grid_limit") == "60.0"


async def test_a_new_setting_in_the_car_wins(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T20:00")
    await house.call(
        "number.set_value", house.entity("number", "car_grid_limit"), value=60
    )
    assert house.entry
    subentry = house.entry.subentries["car"]
    hass.config_entries.async_update_subentry(
        house.entry, subentry, data={**subentry.data, "grid_soc": 85}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("number", "car_grid_limit") == "85.0"


async def part_sun(house: House, car: Charger, **data: object) -> None:
    """0.8 kW spare: more than half of the car's lowest 1.4 kW, less than all."""
    house.pv, house.load, house.battery = 1.3, 0.5, 0.0
    await begin(house, "2026-06-10T11:00", **data)
    await house.minutes(8)


async def test_by_default_the_car_waits_for_full_sun(
    house: House, car: Charger
) -> None:
    await part_sun(house, car)
    assert not car.on


async def test_half_sun_is_enough_when_chosen(house: House, car: Charger) -> None:
    await part_sun(house, car, sun_share=50)
    assert car.on
    assert car.amps == 6


async def test_watch_only_starts_nothing_on_part_sun(
    house: House, car: Charger
) -> None:
    house.pv, house.load, house.battery = 1.3, 0.5, 0.0
    house.freezer.move_to(at("2026-06-10T11:00"))
    data = {**CAR, "sun_share": 50}
    await house.start(
        {"plan": FLAT, "watch_only": True}, [part("car", "car", "Test car", data)]
    )
    house.calls.clear()
    await house.minutes(8)
    assert car.said() == []


async def test_full_sun_while_the_battery_level_is_unknown(
    house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T11:00", sun_share=50)
    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        house.hass.states.async_set(SOC, "unavailable")

    house.report = report  # type: ignore[method-assign]
    await house.tick()
    hub = house.hub
    assert hub.data.meters.soc is None
    assert hub._sun_share(hub.cars["car"]) == 1.0


async def test_no_home_battery_keeps_the_chosen_share(
    house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T11:00", sun_share=50, options={"has_battery": False})
    await house.tick()
    hub = house.hub
    assert hub._sun_share(hub.cars["car"]) == 0.5


async def test_a_known_battery_keeps_the_chosen_share(
    house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T11:00", sun_share=50)
    await house.tick()
    hub = house.hub
    assert hub._sun_share(hub.cars["car"]) == 0.5
