# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Where the day starts for the money, and sun that no forecast speaks of."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from custom_components.hecs.coordinator import Data
from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, TOU, House, at
from .conftest import Sky

# ------------------------------------- money-18 and lead-05: midnight inside an hour


def even(first: str, count: int, price: float = 0.30) -> list[HourRow]:
    """Hours in which the house bought 1 kWh each, all at one price."""
    start = int(at(first).timestamp())
    assert start % 3600 == 0  # saved hours are UTC hours
    return [
        HourRow(
            ts=start + n * 3600,
            load=1.0,
            grid_in=1.0,
            cost=price,
            seconds=3600.0,
        )
        for n in range(count)
    ]


async def begin(house: House, zone: str, plan: dict[str, Any]) -> None:
    """A house in this zone, on this plan."""
    await house.hass.config.async_update(time_zone=zone)
    house.freezer.move_to(at("2026-06-01T06:30"))
    await house.start({"plan": plan})


def count(house: House, now: str, rows: list[HourRow]) -> Data:
    """The money at this moment, from exactly these hours."""
    house.hub.ledger.rows = {r.ts: r for r in rows}
    house.hub._money(at(now), house.hub.data)
    return house.hub.data


# 1 kW all night at 0.30, and 1.00 supply charge. In Adelaide (UTC+9:30) at 06:30,
# 6.5 hours of the day have passed: 6.5 x 0.30 + 1.00 = 2.95. In Kathmandu
# (UTC+5:45) at 06:45 it is 6.75 x 0.30 + 1.00 = 3.025.
@pytest.mark.parametrize(
    ("zone", "minute", "now", "cost"),
    [
        ("Australia/Adelaide", "30", "06:30", 2.95),
        ("Asia/Kathmandu", "45", "06:45", 3.025),
        # Midnight falls between two saved hours: 6 x 0.30 + 1.00 = 2.80.
        pytest.param("Australia/Brisbane", "00", "06:00", 2.80, id="control-brisbane"),
    ],
)
async def test_money_18_today_starts_at_local_midnight(
    house: House, zone: str, minute: str, now: str, cost: float
) -> None:
    """Energy bought right after midnight belongs to the new day and the new month."""
    await begin(house, zone, FLAT)
    data = count(house, f"2026-06-01T{now}", even(f"2026-05-31T23:{minute}", 7))
    assert data.today is not None
    assert data.month is not None
    assert data.today.actual == pytest.approx(cost)
    assert data.month.actual == pytest.approx(cost)
    # One day, and all of it measured.
    assert data.month.supply == data.today.supply == pytest.approx(1.0)
    assert data.month.days == 1
    assert data.month.missing_hours == pytest.approx(0.0)
    assert data.today.saved_total == pytest.approx(0.0)


async def test_money_18_the_day_before_keeps_its_hours(house: House) -> None:
    """In the middle of a month the whole hour stays in the month, once."""
    await begin(house, "Australia/Adelaide", FLAT)
    data = count(house, "2026-06-10T06:30", even("2026-06-09T22:30", 8))
    assert data.today is not None
    assert data.month is not None
    # 6.5 x 0.30 + 1.00 today. The month has all 8 kWh and two days of supply.
    assert data.today.actual == pytest.approx(2.95)
    assert data.month.actual == pytest.approx(4.40)


async def test_money_18_a_price_that_changes_at_midnight(house: House) -> None:
    """The time after midnight costs the price after midnight."""
    await begin(house, "Australia/Adelaide", TOU)
    # 0.30 until midnight, 0.08 until 06:00, then 0.30 again, at an even 1 kW.
    # Both hours with a change inside cost 0.5 x 0.30 + 0.5 x 0.08 = 0.19.
    rows = even("2026-05-31T23:30", 7, price=0.08)
    rows[0], rows[6] = replace(rows[0], cost=0.19), replace(rows[6], cost=0.19)
    data = count(house, "2026-06-01T06:30", rows)
    assert data.today is not None
    # 6 hours at 0.08 and half an hour at 0.30: 0.48 + 0.15 + 1.00 = 1.63.
    assert data.today.actual == pytest.approx(1.63)
    # All of it was bought for the house at the plan's own prices: nothing is saved.
    assert data.today.saved_total == pytest.approx(0.0)
    # Only the last half hour was above 0.08: 0.5 x (0.30 - 0.08) = 0.11.
    assert data.gap_month == pytest.approx(0.11)


async def test_money_18_a_kept_price_and_what_was_sold(house: House) -> None:
    """An hour with its own price, and what was sold, are cut the same way."""
    await begin(house, "Australia/Adelaide", FLAT)
    rows = even("2026-05-31T23:30", 7)
    rows[0] = replace(rows[0], cost=0.40, price_in=0.40, price_out=0.05)
    data = count(house, "2026-06-01T06:30", rows)
    assert data.today is not None
    # 0.5 x 0.40 + 6 x 0.30 + 1.00 = 3.00.
    assert data.today.actual == pytest.approx(3.00)
    # 2 kWh sold at 0.05 in the hour of midnight. Half of it is today's:
    # 6 x 0.30 - 1 x 0.05 + 1.00 = 2.75.
    rows[0] = HourRow(ts=rows[0].ts, pv=2.0, grid_out=2.0, credit=0.10, seconds=3600.0)
    data = count(house, "2026-06-01T06:30", rows)
    assert data.today is not None
    assert data.today.actual == pytest.approx(2.75)


async def test_money_18_cost_today_just_after_midnight(house: House) -> None:
    """The sensor shows the new day while the hour of midnight still runs."""
    house.load = 1.2
    house.battery = 0.0
    await house.hass.config.async_update(time_zone="Australia/Adelaide")
    house.freezer.move_to(at("2026-06-09T23:30:10"))
    await house.start({"plan": FLAT})
    await house.tick(26, seconds=110)  # to 00:17:50
    house.hub._bills_at = 0.0
    await house.tick(1, seconds=130)  # to 00:20:00
    # 1.2 kW for 20 minutes is 0.4 kWh. 0.4 x 0.30 + 1.00 = 1.12. The first ten
    # seconds of the hour were not measured, which moves this by 0.001 at most.
    assert float(house.state("sensor", "cost_today")) == pytest.approx(1.12, abs=0.002)
    assert house.attributes("sensor", "cost_today")["supply_charge"] == 1.0


# -------------------------------------------------- gapmoney-02: no forecast at all


@pytest.mark.parametrize("measured", [False, True])
async def test_gapmoney_02_no_forecast_is_not_a_day_without_sun(
    house: House, sky: Sky, measured: bool
) -> None:
    """Without a forecast for today, the sun still to come is unknown and not 0."""
    sky.status = 500
    house.freezer.move_to(at("2026-06-10T08:05"))
    await house.start()
    if measured:
        # One hour of sun this morning says nothing about the hours to come.
        start = int(at("2026-06-10T07:00").timestamp())
        house.hub.ledger.rows[start] = HourRow(
            ts=start, pv=1.0, load=0.5, grid_out=0.5, seconds=3600.0
        )
        house.hub._replan = True
        await house.tick()
    assert house.state("sensor", "solar_left") == "unknown"
    assert house.state("sensor", "solar_today") == "unknown"
    # The evening review must not judge the day against 0 kWh either.
    assert house.hub.expect["solar"] is None


async def test_gapmoney_02_a_forecast_gives_numbers(house: House) -> None:
    """Control: the same morning with a forecast shows the sun to come."""
    house.freezer.move_to(at("2026-06-10T08:05"))
    await house.start()
    assert float(house.state("sensor", "solar_left")) > 5
    assert float(house.state("sensor", "solar_today")) > 5


async def test_gapmoney_02_after_sunset_nothing_is_left(house: House) -> None:
    """Control: a forecast that ends at sunset still says 0 in the evening."""
    house.freezer.move_to(at("2026-06-10T20:05"))
    await house.start()
    hub = house.hub
    # Some forecasters only list the hours with sun: 7:00 to 17:00, today and tomorrow.
    hub.forecasts.solar = {
        "test": {
            int(at(f"2026-06-{day}T{hour:02}:00").timestamp()) + half: 0.5
            for day in (10, 11)
            for hour in range(7, 17)
            for half in (0, 1800)
        }
    }
    # 3 kWh were made today.
    noon = int(at("2026-06-10T12:00").timestamp())
    hub.ledger.rows[noon] = HourRow(ts=noon, pv=3.0, grid_out=3.0, seconds=3600.0)
    hub._replan = True
    await house.tick()
    assert float(house.state("sensor", "solar_left")) == 0.0
    assert float(house.state("sensor", "solar_today")) == pytest.approx(3.0)
