# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car that HECS only watches, in the history read at the first start."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import FLAT, GRID, House, at, part
from .test_audit_clife_b import NO_BATTERY
from .test_backfill import add_statistics
from .test_cars import CAR, POWER

WATCHED = {"switch": "", "current": ""}


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


@pytest.mark.parametrize(
    ("data", "metered", "car_kwh", "clear"),
    [
        # HECS never books a watched car, so its 3 of the 5 kWh are house use.
        pytest.param(WATCHED, True, 0.0, True, id="watched"),
        # Its meter kept no averages. The 5 kWh are house use all the same.
        pytest.param(WATCHED, False, 0.0, True, id="watched_no_history"),
        pytest.param({}, True, 3.0, True, id="switch_control"),
        # 5 kW may hide a car of 7.36 kW, so these hours teach nothing.
        pytest.param({}, False, 0.0, False, id="switch_no_history_control"),
    ],
)
async def test_energy_07_a_watched_car_in_the_history_is_house_use(
    hass: HomeAssistant,
    house: House,
    data: dict[str, str],
    metered: bool,
    car_kwh: float,
    clear: bool,
) -> None:
    """The history counts a car the same way as the readings of today do."""
    monday = int(at("2026-06-08T00:00").timestamp())
    hours = range(monday, monday + 2 * 86400, 3600)
    await add_statistics(hass, GRID, "W", dict.fromkeys(hours, 5000.0))
    if metered:
        await add_statistics(hass, POWER, "W", dict.fromkeys(hours, 3000.0))
    own = {**NO_BATTERY, "has_solar": False, "solar_power": [], "plan": FLAT}
    await house.start(own, [part("car", "car", "Test car", {**CAR, **data})])
    rows = house.hub.ledger.rows
    assert [rows[ts].load for ts in hours] == pytest.approx([5.0] * 48)
    assert [rows[ts].ev for ts in hours] == pytest.approx([car_kwh] * 48)
    assert all(house.hub.use_known(rows[ts]) is clear for ts in hours)
    learned = house.hub.load_model.work[12]
    assert (learned.n > 0) is clear
    if clear:
        assert learned.value == pytest.approx(5.0 - car_kwh)
