# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who gets the spare sun: the order, and how the home battery hands it over."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.setup import async_setup_component

from custom_components.hecs.core import ev, loads

from .common import FLAT, House, at, part
from .test_cars import CAR, Charger, begin
from .test_loads import PUMP, pump


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house, and a switch for a pump beside it."""
    both: dict[str, Any] = {"test_charger": {}, "test_pump": {}}
    assert await async_setup_component(
        house.hass, "input_boolean", {"input_boolean": both}
    )
    charger = Charger(house)
    await charger.add()
    house.extra = lambda: (
        charger.kw() + (1.0 if house.hass.states.is_state(PUMP, "on") else 0.0)
    )
    return charger


async def sunny(house: House, soc: float, **options: Any) -> None:
    """Late morning with 5 kW more sun than the house needs."""
    house.soc, house.pv, house.load = soc, 5.5, 0.5
    await begin(house, "2026-06-10T11:00", options={"share_early": False, **options})


def spare(house: House) -> dict[str, Any]:
    """What the spare sun sensor says about the order."""
    return house.attributes("sensor", "spare_power")


async def test_the_battery_keeps_the_sun_while_it_is_low(
    house: House, car: Charger
) -> None:
    await sunny(house, 60)
    await house.minutes(5)
    assert car.said() == []
    assert house.state("sensor", "spare_power") == "0.0"
    assert spare(house)["battery_hands_over"] == 0
    assert spare(house)["order"] == ["Home battery", "Test car"]


async def test_a_charge_power_typed_too_small_still_keeps_the_sun(
    house: House, car: Charger
) -> None:
    """The battery takes 5 kW. With 3 typed in, the car must not get the other 2."""
    await sunny(house, 60, max_charge=3.0)
    await house.minutes(6)
    assert car.said() == []
    assert house.state("sensor", "spare_power") == "0.0"


async def test_a_car_beside_a_slow_battery_runs_evenly(
    house: House, car: Charger
) -> None:
    """A battery that takes only 2 kW leaves 3 for the car, with no gaps."""
    house.battery = 2.0
    await sunny(house, 60)
    await house.minutes(5)
    assert car.on
    assert car.amps == 13
    lowest = 32.0
    for _ in range(80):  # 40 minutes, past the time the battery is offered more
        await house.tick()
        assert car.on
        lowest = min(lowest, car.amps)
    assert lowest >= 10
    assert car.amps == 13


async def test_the_battery_hands_over_gently(house: House, car: Charger) -> None:
    """Between the two levels the car gets a growing part, never all at once."""
    await sunny(house, 85)
    await house.minutes(4)
    assert car.on
    first = car.amps
    assert 6 <= first <= 13  # all 5 kW would be 21 A
    assert 0 < spare(house)["battery_hands_over"] < 100
    await house.minutes(60)
    assert car.amps > first
    assert car.amps >= 19
    assert house.soc > 92  # the battery kept filling all the while


async def test_the_same_level_twice_hands_over_at_once(
    house: House, car: Charger
) -> None:
    await sunny(house, 85, share_from=80, share_full=80)
    await house.minutes(4)
    assert car.on
    assert car.amps >= 20
    assert spare(house)["battery_hands_over"] == 100


async def test_a_car_ahead_of_the_battery_gets_the_sun_first(
    house: House, car: Charger
) -> None:
    await sunny(house, 50, spare_order=["car", "battery"])
    await house.minutes(4)
    assert car.on
    assert car.amps >= 20
    assert spare(house)["order"] == ["Test car", "Home battery"]
    assert spare(house)["battery_hands_over"] == 0  # and still the car has it


async def test_plenty_of_sun_to_come_hands_over_sooner(
    house: House, car: Charger
) -> None:
    """The battery will fill anyway, so the car need not wait for 80%."""
    house.soc, house.pv, house.load = 60, 5.5, 0.5
    await begin(house, "2026-06-10T09:00")
    hub = house.hub
    hub.data.solar_left = 30.0
    assert hub._share_levels(at("2026-06-10T09:05")) == (30.0, 45.0)
    hub.data.solar_left = 1.0
    assert hub._share_levels(at("2026-06-10T09:05")) == (80.0, 95.0)


async def pair(house: House, car: Charger, **options: Any) -> None:
    """A car and a pump, with sun for only one of them. The battery is full."""
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, 2.4, 0.5
    parts = [part("car", "car", "Test car", CAR), pump()]
    await house.start({"plan": FLAT, **options}, parts)
    await house.control()
    await house.minutes(12)


async def test_usually_the_car_comes_before_the_pump(
    house: House, car: Charger
) -> None:
    await pair(house, car)
    assert car.on
    assert house.hass.states.is_state(PUMP, "off")
    assert spare(house)["order"] == ["Home battery", "Test car", "Test pump"]


async def test_a_saved_order_puts_the_pump_first(house: House, car: Charger) -> None:
    await pair(house, car, spare_order=["battery", "pump", "car"])
    assert house.hass.states.is_state(PUMP, "on")
    assert not car.on
    assert spare(house)["order"] == ["Home battery", "Test pump", "Test car"]


@pytest.mark.parametrize(
    ("order", "ahead", "jobs"),
    [
        (["pump", "battery", "car"], {"pump"}, ["pump", "car"]),
        (["car", "battery", "pump"], {"car"}, ["car", "pump"]),
        (["battery", "car", "pump"], set(), ["car", "pump"]),
    ],
)
async def test_a_saved_order_ranks_the_plan_too(
    house: House, car: Charger, order: list[str], ahead: set[str], jobs: list[str]
) -> None:
    """The planner books time for them in the same order."""
    house.freezer.move_to(at("2026-06-10T08:00"))
    house.soc, house.pv, house.load = 30, 0.5, 0.5
    parts = [part("car", "car", "Test car", CAR), pump(daily_minutes=120)]
    await house.start({"plan": FLAT, "spare_order": order}, parts)
    hub = house.hub
    assert hub._before_battery() == ahead
    now = at("2026-06-10T08:00")
    for load in hub.loads.values():
        load.mode = loads.SMART
    for one in hub.cars.values():
        one.mode = ev.SMART
    found = hub._jobs(now.timestamp(), now, hub.slots)
    assert [job.key for job in found] == jobs


@pytest.mark.parametrize(
    ("solar", "pump_kw", "amps", "after"),
    [
        (2.4, 1.0, 0, 8),  # under the 6 A minimum until the pump stops
        (3.4, 1.0, 8, 12),
        (5.8, 3.5, 7, 23),  # more than one step of the charger's ramp
    ],
)
async def test_car_waits_for_power_the_running_pump_still_needs(
    house: House, car: Charger, solar: float, pump_kw: float, amps: int, after: int
) -> None:
    """The car comes first but cannot use the pump's share until it stops."""
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, solar, 0.5
    car.plugged = False
    house.extra = lambda: (
        car.kw() + (pump_kw if house.hass.states.is_state(PUMP, "on") else 0.0)
    )
    parts = [part("car", "car", "Test car", CAR), pump(kw=pump_kw, min_on=15)]
    await house.start({"plan": FLAT}, parts)
    await house.control()
    await house.minutes(3)
    assert house.hass.states.is_state(PUMP, "on")
    car.plugged = True
    for _ in range(10):
        await house.tick()
        assert house.hass.states.is_state(PUMP, "on")
        assert car.kw() + pump_kw <= solar - house.load
    assert car.kw() == pytest.approx(amps * 0.23)
    await house.minutes(17)
    assert house.hass.states.is_state(PUMP, "off")
    assert car.on
    assert car.amps == after
