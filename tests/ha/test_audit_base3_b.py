# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the yearly cost at rest."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, TOU, House, at
from .insight_helpers import nights, restart_with, saved_day
from .test_audit_money_a import LIVE, PRICE

DAY = date(2026, 6, 9)  # the day before the house fixture's Wednesday

# ------------------------------------------ gapmoney-03: the yearly cost at rest

# 100 W all year is 0.1 x 8760 = 876 kWh.


def at_rest(last: date = DAY) -> dict[str, Any]:
    """Three saved nights of 100 W."""
    return {
        "insight": {
            "baseload": {"nights": nights(last, 0.1, 0.1, 0.1), "hours": []},
            "rising_told": False,
            "replay_told": True,
        }
    }


def window(rate: float, **more: Any) -> dict[str, Any]:
    """A price period of a plan."""
    return {
        "name": "Peak",
        "rate": rate,
        "start": "00:00",
        "end": "24:00",
        "days": "all",
        "months": [],
        "direction": "import",
        **more,
    }


def priced(day: date, by_hour: dict[int, float]) -> list[HourRow]:
    """A finished day on a plan with live prices."""
    rows = saved_day(day, load=0.5, grid_in=0.5)
    for hour, row in enumerate(rows):
        row.price_in, row.price_out = by_hour[hour], 0.05
    return rows


async def test_gapmoney_03_a_holiday_tomorrow_does_not_change_the_year(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """One public holiday is not the price of a year."""
    peak = window(0.55, start="15:00", end="21:00", days="weekdays")
    plan = {**TOU, "base_rate": 0.24, "windows": [peak]}
    await restart_with(house, hass_storage, store=at_rest(), plan=plan)
    house.hub.holidays[date(2026, 6, 11)] = True
    # A weekday is (18 x 0.24 + 6 x 0.55) / 24 = 0.3175. The holiday is 0.24: 210.24.
    assert house.hub.insight.yearly_cost() == pytest.approx(278.13, abs=0.005)


async def test_gapmoney_03_free_hours_tomorrow_do_not_change_the_year(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A free-power offer of three hours comes once, not every day of the year."""
    await restart_with(house, hass_storage, store=at_rest(), plan=FLAT)
    free = (at("2026-06-11T14:00"), at("2026-06-11T17:00"), 0.0)
    house.hub.tariff.events = [free]
    # 876 x 0.30. With three free hours in each day it would be 229.95.
    assert house.hub.insight.yearly_cost() == pytest.approx(262.80, abs=0.005)
    assert house.hub.tariff.events == [free]  # the plan itself keeps the offer


@pytest.mark.parametrize("today", ["2026-06-10", "2026-12-16", "2026-11-30"])
async def test_gapmoney_03_a_summer_price_counts_for_its_own_months(
    house: House, hass_storage: dict[str, Any], today: str
) -> None:
    """The cost of a year is the same in winter and in summer."""
    house.freezer.move_to(at(f"{today}T01:00:10"))
    plan = {**TOU, "base_rate": 0.20, "windows": [window(0.50, months=[12, 1, 2])]}
    store = at_rest(date.fromisoformat(today) - timedelta(days=1))
    await restart_with(house, hass_storage, store=store, plan=plan)
    # (3 x 0.50 + 9 x 0.20) / 12 = 0.275, times 876.
    assert house.hub.insight.yearly_cost() == pytest.approx(240.90, abs=0.005)


async def test_gapmoney_03_live_prices_count_and_not_the_fallback(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """On live prices the cost comes from the prices that were real."""
    hass.states.async_set(PRICE, "0.12")
    usual = {hour: 0.10 if hour < 12 else 0.20 for hour in range(24)}
    rows = [row for back in (3, 2, 1) for row in priced(DAY - timedelta(back), usual)]
    # One more morning, twice as dear. Each hour of the day still counts alike.
    rows += priced(DAY, {**usual, **dict.fromkeys(range(12), 0.20)})[:12]
    await restart_with(house, hass_storage, rows=rows, store=at_rest(), plan=LIVE)
    # Mornings: (3 x 0.10 + 0.20) / 4 = 0.125. Afternoons 0.20. The mean is 0.1625.
    # Times 876 is 142.35.
    cost = house.attributes("sensor", "always_on")["yearly_cost"]
    assert cost == pytest.approx(142.35, abs=0.01)


@pytest.mark.parametrize("days", [0, 2])
async def test_gapmoney_03_too_few_live_prices_give_no_cost(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], days: int
) -> None:
    """The price on the form is only a fallback, so the cost is not known yet."""
    hass.states.async_set(PRICE, "0.12")
    usual = dict.fromkeys(range(24), 0.12)
    rows = [row for back in range(days) for row in priced(DAY - timedelta(back), usual)]
    rows.sort(key=lambda row: row.ts)
    await restart_with(house, hass_storage, rows=rows, store=at_rest(), plan=LIVE)
    shown = house.attributes("sensor", "always_on")
    assert shown["yearly_cost"] is None
    assert shown["yearly_kwh"] == 876  # what it uses is known


@pytest.mark.parametrize(
    ("plan", "cost"),
    [
        # (6 x 0.08 + 12 x 0.30 + 6 x 0.60) / 24 = 0.32, times 876.
        pytest.param(TOU, 280.32, id="time-of-use"),
        pytest.param(FLAT, 262.80, id="flat"),
        # The figure is for weekdays, as it was.
        pytest.param(
            {**FLAT, "windows": [window(0.60, days="weekends")]}, 262.80, id="weekend"
        ),
    ],
)
async def test_gapmoney_03_control_an_ordinary_plan_keeps_its_figure(
    house: House, hass_storage: dict[str, Any], plan: dict[str, Any], cost: float
) -> None:
    """A plan that is the same all year gives what it gave before."""
    await restart_with(house, hass_storage, store=at_rest(), plan=plan)
    shown = house.attributes("sensor", "always_on")["yearly_cost"]
    assert shown == pytest.approx(cost, abs=0.005)
