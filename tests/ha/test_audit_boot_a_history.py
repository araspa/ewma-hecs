# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of day one: what past hours may teach when a reading was never there."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import HourRow

from .common import BATTERY, GRID, SOC, SOLAR, House, at
from .test_audit_coord_energy_history import NO_BATTERY, NO_SOLAR, past
from .test_backfill import add_statistics

BOUGHT = "sensor.test_bought"
SOLD = "sensor.test_sold"


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


def row_at(house: House, hour: int) -> HourRow | None:
    """The saved hour of 5 June that starts at this local hour."""
    return house.hub.ledger.rows.get(int(at(f"2026-06-05T{hour:02}:00").timestamp()))


@pytest.mark.parametrize("export", [True, False], ids=["control", "not_chosen"])
async def test_cardsflow_02_past_export_nobody_measured_is_unknown(
    hass: HomeAssistant, house: House, export: bool
) -> None:
    """Past hours of a home that may have sold power teach nothing without its export."""
    # By hand, home = sun + bought - sold: 5.0 + 0 - 4.2 = 0.8 kW by day,
    # and 0 + 0.8 - 0 = 0.8 kW at night.
    day = range(9, 15)
    await add_statistics(hass, BOUGHT, "kW", past(lambda h: 0.0 if h in day else 0.8))
    await add_statistics(hass, SOLAR, "kW", past(lambda h: 5.0 if h in day else 0.0))
    await add_statistics(hass, SOLD, "kW", past(lambda h: 4.2 if h in day else 0.0))
    grid = {
        "grid_layout": "split",
        "grid_power": [],
        "grid_import": [BOUGHT],
        "grid_export": [SOLD] if export else [],
    }
    await house.start({**NO_BATTERY, **grid})
    noon = row_at(house, 12)
    if export:
        assert noon is not None
        assert noon.load == pytest.approx(0.8)
        expected = house.hub.expected_load(at("2026-06-11T12:00"))
        assert expected == pytest.approx(0.8, abs=0.1)
    else:
        assert noon is None  # not a house that used all 5.0 kW


async def test_cardsflow_02_past_of_a_home_that_cannot_sell_still_teaches(
    hass: HomeAssistant, house: House
) -> None:
    """Without solar or a battery the meter for buying is the whole story."""
    await add_statistics(hass, BOUGHT, "kW", past(lambda _: 1.5))
    grid = {"grid_layout": "split", "grid_power": [], "grid_import": [BOUGHT]}
    await house.start({**NO_BATTERY, **NO_SOLAR, **grid})
    noon = row_at(house, 12)
    assert noon is not None
    assert noon.load == pytest.approx(1.5)
    expected = house.hub.expected_load(at("2026-06-11T12:00"))
    assert expected == pytest.approx(1.5, abs=0.1)


@pytest.mark.parametrize("part", ["sun", "battery"])
@pytest.mark.parametrize("sensor", [True, False], ids=["control", "direct"])
async def test_past_sun_or_battery_with_no_sensor_is_unknown(
    hass: HomeAssistant, house: House, part: str, sensor: bool
) -> None:
    """Solar or a battery that only a direct connection reads has no past to count."""
    # By hand, home = sun + grid + discharge. A home of 1.0 kW with 5.0 kW of sun
    # sells 4.0 kW, and one with 0.6 kW from the battery buys 0.4 kW.
    if part == "sun":
        power = past(lambda h: 5.0 if h == 12 else 0.0)
        await add_statistics(hass, SOLAR, "kW", power)
        grid = past(lambda h: -4.0 if h == 12 else 1.0)
        options = {**NO_BATTERY, "solar_power": [SOLAR] if sensor else []}
    else:
        power = past(lambda h: -0.6 if h == 12 else 0.0)
        await add_statistics(hass, BATTERY, "kW", power)
        grid = past(lambda h: 0.4 if h == 12 else 1.0)
        chosen = {"battery_power": [BATTERY] if sensor else [], "battery_soc": SOC}
        options = {**NO_SOLAR, **chosen}
    await add_statistics(hass, GRID, "kW", grid)
    await house.start(options)
    noon = row_at(house, 12)
    if sensor:
        assert noon is not None
        assert noon.load == pytest.approx(1.0)
    else:
        assert noon is None  # not a home that used 0 or 0.4 kW
