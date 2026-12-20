# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Each charge at home: how much, from where, and what it cost."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.sensor import SESSION_FIELDS

from .common import FLAT, House, at, part
from .test_cars import CAR, Charger, begin


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house, the home battery standing still."""
    charger = Charger(house)
    house.soc, house.battery = 100, 0.0
    await charger.add()
    return charger


def charge(house: House) -> dict[str, object]:
    return house.attributes("sensor", "car_last_charge")


async def test_a_charge_from_the_grid(house: House, car: Charger) -> None:
    house.pv = 0.0
    await begin(house, "2026-06-10T20:00", "now")
    assert house.state("sensor", "car_last_charge") == "unknown"
    await house.minutes(20)
    assert car.on
    now = charge(house)
    so_far = now["charging_now"]
    assert isinstance(so_far, float)
    assert 1.5 < so_far < 3.0
    assert house.state("sensor", "car_last_charge") == "unknown"  # not finished
    car.plugged = False
    await house.minutes(2)
    done = charge(house)
    assert done["charging_now"] is None
    kwh = float(house.state("sensor", "car_last_charge"))
    assert kwh == pytest.approx(so_far, abs=0.3)
    assert done["from_grid_kwh"] == pytest.approx(kwh, abs=0.05)
    assert done["from_sun_kwh"] == 0
    assert done["from_battery_kwh"] == 0
    assert done["sun_share"] == 0
    assert done["cost"] == pytest.approx(kwh * 0.30, abs=0.05)
    assert done["price_per_kwh"] == pytest.approx(0.30, abs=0.001)
    assert done["start"] is not None
    assert done["end"] is not None
    recent = done["recent"]
    assert isinstance(recent, list)
    assert len(recent) == 1
    assert set(recent[0]) == set(SESSION_FIELDS)
    assert set(SESSION_FIELDS) <= set(done)
    assert recent[0]["end"] == done["end"]


async def test_a_charge_on_spare_sun(house: House, car: Charger) -> None:
    house.pv, house.load = 6.0, 0.5
    await begin(house, "2026-06-10T11:00")
    await house.minutes(25)
    assert car.on
    car.plugged = False
    await house.minutes(2)
    done = charge(house)
    assert done["sun_share"] == 100
    assert done["cost"] == 0
    assert done["from_grid_kwh"] == 0


async def test_watch_only_still_counts(house: House, car: Charger) -> None:
    """Counting is reading only. A charge started by hand is counted too."""
    house.pv = 0.0
    house.freezer.move_to(at("2026-06-10T20:00"))
    parts = [part("car", "car", "Test car", CAR)]
    await house.start({"plan": FLAT, "watch_only": True}, parts)
    await house.call("input_boolean.turn_on", "input_boolean.test_charger")
    house.calls.clear()
    await house.minutes(20)
    assert car.said() == []
    so_far = charge(house)["charging_now"]
    assert isinstance(so_far, float)
    assert so_far > 1.5


async def test_kept_over_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    house.pv = 0.0
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(20)
    car.plugged = False
    await house.minutes(2)
    before = house.state("sensor", "car_last_charge")
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("sensor", "car_last_charge") == before


async def test_an_unknown_grid_counts_nothing(house: House, car: Charger) -> None:
    house.pv = 0.0
    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        house.hass.states.async_set("sensor.test_grid_power", "unavailable")

    house.report = report  # type: ignore[method-assign]
    house.freezer.move_to(at("2026-06-10T20:00"))
    parts = [part("car", "car", "Test car", CAR)]
    await house.start({"plan": FLAT, "watch_only": True}, parts)
    await house.call("input_boolean.turn_on", "input_boolean.test_charger")
    await house.minutes(10)
    assert car.on  # switched on by hand, and HECS only watches
    assert house.state("sensor", "car_last_charge") == "unknown"
    assert charge(house)["charging_now"] is None
