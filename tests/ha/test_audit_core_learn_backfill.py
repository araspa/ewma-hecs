# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the first start in winter, with a history but no outdoor thermometer."""

from __future__ import annotations

from math import pi, sin
from typing import Any

import pytest
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from .common import GRID, House, at
from .conftest import Sky
from .test_backfill import add_statistics

OUTDOOR = "sensor.test_outdoor"


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


def _outside(ts: int) -> float:
    """5 C at night and up to 15 C at noon, the same as the pretend forecast."""
    hour = dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour + 0.5
    return 5.0 + (10.0 * sin((hour - 6) / 12 * pi) if 6 <= hour < 18 else 0.0)


async def _add_temperatures(hass: HomeAssistant, hours: range) -> None:
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": OUTDOOR,
            "unit_class": "temperature",
            "unit_of_measurement": "°C",
        },
        [
            {"start": dt_util.utc_from_timestamp(ts), "mean": _outside(ts)}
            for ts in hours
        ],
    )
    await async_wait_recording_done(hass)


@pytest.mark.parametrize("thermometer", [False, True])
async def test_learn_12_first_start_in_winter_counts_heating_once(
    hass: HomeAssistant, house: House, sky: Sky, thermometer: bool
) -> None:
    """A house that used 36 kWh on every cold day is forecast to use about 36 kWh."""
    sky.warm = 10.0  # tomorrow is as cold as the days before
    first = int(at("2026-05-20T00:00").timestamp())
    hours = range(first, int(at("2026-06-10T01:00").timestamp()), 3600)
    await add_statistics(hass, GRID, "W", dict.fromkeys(hours, 1500.0))
    options: dict[str, Any] = {
        "has_battery": False,
        "has_solar": False,
        "solar_power": [],
        "battery_power": [],
        "battery_soc": None,
    }
    if thermometer:
        await _add_temperatures(hass, hours)
        hass.states.async_set(
            OUTDOOR,
            "5.0",
            {"unit_of_measurement": "°C", "device_class": "temperature"},
        )
        options["outdoor_temp"] = OUTDOOR
    house.load = 1.5
    await house.start(options)
    await house.minutes(6)
    assert house.hub.load_model.days_learned == 21
    # 24 h x 1.5 kWh = 36 kWh. Heating counted a second time adds 0.05 kWh for each
    # degree-hour below 16 C: 24 x 11 - 10 x 7.7 = 187 degree-hours, so 9.4 kWh.
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(36, abs=2)
