# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The first start, in a house that already has history in the recorder."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from .common import GRID, SOLAR, House, at


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


async def add_statistics(
    hass: HomeAssistant, entity_id: str, unit: str | None, rows: dict[int, float]
) -> None:
    """Hourly averages, as the recorder keeps them."""
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": entity_id,
            "unit_class": "power" if unit else None,
            "unit_of_measurement": unit,
        },
        [
            {"start": dt_util.utc_from_timestamp(ts), "mean": mean}
            for ts, mean in rows.items()
        ],
    )
    await async_wait_recording_done(hass)


async def test_the_first_start_learns_from_the_recorder(
    hass: HomeAssistant, house: House
) -> None:
    """Nine days into June, with a history in W and in kW."""
    first = int(at("2026-06-01T00:00").timestamp())
    grid, sun = {}, {}
    for ts in range(first, int(at("2026-06-10T01:00").timestamp()), 3600):
        hour = dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour
        sun[ts] = 3.0 if 9 <= hour < 15 else 0.0
        grid[ts] = (1.0 - sun[ts]) * 1000
    del grid[first + 5 * 3600]  # a gap is no zero
    await add_statistics(hass, GRID, "W", grid)
    await add_statistics(hass, SOLAR, "kW", sun)
    await house.start({"has_battery": False, "battery_power": [], "battery_soc": None})
    await house.minutes(6)
    rows = house.hub.ledger.rows
    assert first + 5 * 3600 not in rows
    assert all(r.load == pytest.approx(1.0) for r in rows.values() if r.seconds > 3500)
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(24, abs=2)
    # 9 days of supply, 18 hours bought and 6 hours sold a day. The tenth has begun.
    night, dear, rest = 6 * 0.08, 6 * 0.60, 6 * 0.30
    expected = 10 + 9 * (night + dear + rest - 6 * 2 * 0.05)
    assert float(house.state("sensor", "cost_month")) == pytest.approx(
        expected, abs=0.25
    )
    assert float(house.state("sensor", "saved_month")) > 9 * 6 * 0.30 * 0.9


async def test_a_power_history_with_no_unit_is_in_watts(
    hass: HomeAssistant, house: House
) -> None:
    """The same as a live reading with no unit."""
    first = int(at("2026-06-08T00:00").timestamp())
    grid = dict.fromkeys(
        range(first, int(at("2026-06-10T01:00").timestamp()), 3600), 800.0
    )
    await add_statistics(hass, GRID, None, grid)
    await house.start(
        {
            "has_battery": False,
            "has_solar": False,
            "solar_power": [],
            "battery_power": [],
            "battery_soc": None,
        }
    )
    await house.minutes(6)
    rows = [r for r in house.hub.ledger.rows.values() if r.seconds > 3500]
    assert rows
    assert all(r.load == pytest.approx(0.8) for r in rows)
