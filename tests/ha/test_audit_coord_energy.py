# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of the running coordinator: a sensor that fell silent is not believed."""

from __future__ import annotations

from typing import Any

import pytest

from .common import FLAT, House, part

HOUSE_SENSOR = "sensor.test_house_power"
WASHER = "sensor.test_washer"
WATTS = {"unit_of_measurement": "W", "device_class": "power"}


@pytest.mark.parametrize("silent", [False, True], ids=["control", "silent"])
async def test_energy_02_silent_house_sensor_is_not_used(
    house: House, silent: bool
) -> None:
    """A house sensor that has been silent for over 15 minutes is not used."""
    put = house.hass.states.async_set
    put(HOUSE_SENSOR, "500", WATTS)
    house.battery = 0.0
    await house.start({"plan": FLAT, "load_power": [HOUSE_SENSOR]})
    await house.tick()
    assert house.hub.data.load_kw == pytest.approx(0.5)
    house.load = 4.0  # no sun, idle battery: the grid meter now says 4 kW
    for _ in range(80):  # 40 minutes
        if not silent:
            put(HOUSE_SENSOR, "4000", WATTS, force_update=True)
        await house.tick()
    # By hand: 0 solar + 4.0 grid + 0 battery = 4.0 kW. Unknown is honest too.
    used = house.hub.data.load_kw
    assert used is None or used == pytest.approx(4.0)


async def test_a_silent_house_sensor_is_named(house: House) -> None:
    """Health says which sensor fell silent, and forgets it when it is back."""
    put = house.hass.states.async_set
    put(HOUSE_SENSOR, "500", WATTS)
    await house.start({"plan": FLAT, "load_power": [HOUSE_SENSOR]})
    await house.tick()
    problems = house.hub.data.problems
    assert "house_meter" not in problems
    for _ in range(40):  # 20 minutes
        await house.tick()
    assert problems["house_meter"].startswith(
        "The house power sensor has not reported for 20 minutes"
    )
    put(HOUSE_SENSOR, "500", WATTS, force_update=True)
    await house.tick()
    assert "house_meter" not in problems


@pytest.mark.parametrize(
    ("sun", "price"), [(0.0, 0.30), (6.0, 0.05)], ids=["control", "exporting"]
)
async def test_learn_06_run_cost_while_exporting(
    house: House, sun: float, price: float
) -> None:
    """A run on spare sun costs the feed-in money it gave up, not the grid price."""
    put: Any = house.hass.states.async_set
    house.battery = 0.0
    house.pv = sun
    put(WASHER, "1", WATTS)
    await house.start(
        {"plan": FLAT}, [part("appliance", "wash", "Test washer", {"power": WASHER})]
    )
    house.load = 1.5
    for _ in range(120):  # one hour at 1 kW is 1 kWh
        put(WASHER, "1000", WATTS, force_update=True)
        await house.tick()
    house.load = 0.5
    put(WASHER, "1", WATTS)
    await house.minutes(8)
    energy = float(house.state("sensor", "wash_last_run_energy"))
    assert energy == pytest.approx(1.0, abs=0.05)
    # By hand: 6.0 - 1.5 = 4.5 kW goes out all hour. Without the run 1 kWh more
    # is sold for 0.05. Without sun that 1 kWh is bought for 0.30.
    cost = float(house.state("sensor", "wash_last_run_cost"))
    assert cost == pytest.approx(1.0 * price, abs=0.02)
