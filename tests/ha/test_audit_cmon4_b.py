# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The money of a new day when the meters go away just before midnight."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import BATTERY, FLAT, GRID, SOLAR, House, at

MIDNIGHT = "2026-06-01T00:00"


# In Adelaide (UTC+9:30) a saved hour runs from 23:30 to 00:30. The house buys 1 kW at
# 0.30, and a day costs 1.00.
@pytest.mark.parametrize(
    ("measured", "after", "now", "cost", "missing"),
    [
        # Readings from 23:30 to 23:55, which is 1500 seconds. None since.
        pytest.param(1500, 0, "00:10", None, 1 / 6, id="ten-past"),
        pytest.param(1500, 0, "02:00", None, 2.0, id="two-hours-later"),
        # The meters are back at 00:30: 6 x 0.30 + 1.00 = 2.80, half an hour is lost.
        pytest.param(1500, 6, "06:30", 2.80, 0.5, id="back-at-half-past"),
        # Readings up to 00:05, so 300 seconds of today: 0.025 + 1.00 = 1.025.
        pytest.param(2100, 0, "00:20", 1.025, 0.25, id="gone-after-midnight"),
        # All measured up to now: 600 seconds of today are 0.05, and 1.00.
        pytest.param(2400, 0, "00:10", 1.05, 0.0, id="control-still-running"),
        # 6.5 x 0.30 + 1.00 = 2.95.
        pytest.param(3600, 6, "06:30", 2.95, 0.0, id="control-all-measured"),
    ],
)
async def test_lead_128_energy_from_before_midnight_is_not_of_the_new_day(
    house: House,
    measured: int,
    after: int,
    now: str,
    cost: float | None,
    missing: float,
) -> None:
    """The new day and month count only what was surely measured after midnight."""
    await house.hass.config.async_update(time_zone="Australia/Adelaide")
    house.freezer.move_to(at("2026-06-01T06:30"))
    await house.start({"plan": FLAT})
    first = int(at(MIDNIGHT).timestamp()) - 1800
    assert first % 3600 == 0  # saved hours are UTC hours
    house.hub.ledger.rows = {
        first + n * 3600: HourRow(
            ts=first + n * 3600,
            load=seconds / 3600,
            grid_in=seconds / 3600,
            cost=0.30 * seconds / 3600,
            seconds=float(seconds),
        )
        for n, seconds in enumerate([measured, *[3600] * after])
    }
    house.hub._money(at(f"2026-06-01T{now}"), house.hub.data)
    for found in (house.hub.data.today, house.hub.data.month):
        assert found is not None
        assert (found.actual if found.days else None) == pytest.approx(cost)
        assert found.missing_hours == pytest.approx(missing)


@pytest.mark.parametrize(
    ("lost", "cost"),
    [
        pytest.param(True, None, id="gone-at-23:55"),
        # 1.2 kW for ten minutes is 0.2 kWh: 0.06 + 1.00 = 1.06.
        pytest.param(False, 1.06, id="control-still-there"),
    ],
)
async def test_lead_128_cost_today_is_unknown_without_a_reading_today(
    house: House, lost: bool, cost: float | None
) -> None:
    """With no reading since midnight the sensor shows no cost for today."""
    house.load = 1.2
    house.battery = 0.0
    await house.hass.config.async_update(time_zone="Australia/Adelaide")
    house.freezer.move_to(at("2026-06-09T23:30"))
    await house.start({"plan": FLAT})
    await house.tick(15, seconds=100)  # to 23:55
    if lost:
        house.silent = True
        for meter in (GRID, SOLAR, BATTERY):
            house.hass.states.async_set(meter, "unavailable")
    await house.tick(8, seconds=100)  # to 00:08:20
    house.hub._bills_at = 0.0
    await house.tick(1, seconds=100)  # to 00:10
    shown = house.state("sensor", "cost_today")
    if cost is None:
        assert shown == "unknown"
    else:
        assert float(shown) == pytest.approx(cost, abs=0.002)
    assert house.written() == []
