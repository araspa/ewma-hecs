# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of day one: what the recorder's past teaches about the house."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .common import FLAT, GRID, House, at, part
from .test_backfill import add_statistics

CAR_POWER = "sensor.test_charger_power"
HEATER_POWER = "sensor.test_heater_power"
NO_BATTERY: dict[str, Any] = {
    "plan": FLAT,
    "has_battery": False,
    "battery_power": [],
    "battery_soc": None,
}
NO_SOLAR = {"has_solar": False, "solar_power": []}


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


def past(kw: Callable[[int], float | None]) -> dict[int, float]:
    """Hourly averages for 1 to 9 June, given by the local hour; None is a gap."""
    first = int(at("2026-06-01T00:00").timestamp())
    result = {}
    for ts in range(first, int(at("2026-06-10T00:00").timestamp()), 3600):
        value = kw(dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour)
        if value is not None:
            result[ts] = value
    return result


def car(**data: Any) -> Any:
    """A car with a power sensor."""
    return part(
        "car",
        "car",
        "Test car",
        {
            "name": "Test car",
            "tracker": "device_tracker.test_car",
            "power": CAR_POWER,
            "plugged": "binary_sensor.test_plug",
            "car_kwh": 60,
            **data,
        },
    )


@pytest.mark.parametrize("known", [True, False], ids=["control", "unknown"])
async def test_learn_03_unknown_car_power_is_not_house_use(
    hass: HomeAssistant, house: House, known: bool
) -> None:
    """Hours in which the car's power is unknown do not teach it as house use."""
    # By hand: the house uses 1.0 kW, the car 7.0 kW more from 00:00 to 04:00.
    await add_statistics(hass, GRID, "kW", past(lambda h: 8.0 if h < 4 else 1.0))
    if known:
        await add_statistics(
            hass, CAR_POWER, "kW", past(lambda h: 7.0 if h < 4 else 0.0)
        )
    await house.start(
        {**NO_BATTERY, **NO_SOLAR}, [car(switch="input_boolean.test_charger")]
    )
    # An untaught model expects 18 kWh a day, under 2 kW in any hour.
    assert house.hub.expected_load(at("2026-06-11T02:00")) < 2.0


@pytest.mark.parametrize("hole", [False, True], ids=["control", "hole"])
async def test_a_hole_in_a_load_meter_is_not_house_use(
    hass: HomeAssistant, house: House, hole: bool
) -> None:
    """A heater whose meter was offline at night does not teach its use as the house's."""
    # By hand: the house uses 1.0 kW, the heater 5.0 kW more from 00:00 to 04:00.
    await add_statistics(hass, GRID, "kW", past(lambda h: 6.0 if h < 4 else 1.0))
    meter = past(lambda h: 5.0 if h < 4 else 0.0)
    if hole:  # the meter came in on 1 June and lost every night after that
        second = at("2026-06-02T00:00").timestamp()
        meter = {ts: kw for ts, kw in meter.items() if ts < second or not kw}
    await add_statistics(hass, HEATER_POWER, "kW", meter)
    heater = part("load", "heater", "Heater", {"name": "Heater", "kind": "other"})
    heater["data"] |= {
        "kw": 5.0,
        "power": HEATER_POWER,
        "entity": "input_boolean.test_heater",
    }
    await house.start({**NO_BATTERY, **NO_SOLAR}, [heater])
    assert [x.controllable for x in house.hub.loads.values()] == [True]
    assert house.hub.expected_load(at("2026-06-11T02:00")) < 2.0


async def test_a_car_meter_without_history_does_not_stop_the_learning(
    hass: HomeAssistant, house: House
) -> None:
    """Hours in which the house used too little for a car to charge still teach."""
    await add_statistics(hass, GRID, "kW", past(lambda _: 1.5))
    await house.start(
        {**NO_BATTERY, **NO_SOLAR}, [car(switch="input_boolean.test_charger")]
    )
    expected = house.hub.expected_load(at("2026-06-11T02:00"))
    assert expected == pytest.approx(1.5, 0.1)
