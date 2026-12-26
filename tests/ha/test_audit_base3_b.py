# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the yearly cost at rest, a battery behind a selling limit, a watched car."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.session import Session

from .common import FLAT, TOU, House, at
from .insight_helpers import nights, restart_with, saved_day, saved_days
from .test_audit_base_a import CAR, WATCHED_CAR
from .test_audit_money_a import LIVE, PRICE
from .test_curtail import limits, prices, sunny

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


# ------------------------------------------ lead-226: a battery that covers the house


async def test_lead_226_a_battery_that_covers_the_house_shows_weak_sun(
    house: House,
) -> None:
    """Panels are not held back while the battery has to give what they lack.

    By hand: 0.5 kW of sun and 2.5 kW of use, so a full battery gives 2 kW and
    nothing is bought or sold.
    """
    house.freezer.move_to(at("2026-06-10T11:58"))
    house.soc, house.battery, house.pv, house.load = 100.0, -2.0, 0.5, 2.5
    await house.start({"export_limit": 0.0})
    await house.tick(4)
    assert house.hub.data.meters.soc >= 97
    assert house.state("binary_sensor", "solar_limited") == "off"


async def test_lead_226_the_same_while_hecs_has_stopped_the_selling(
    hass: HomeAssistant, house: House
) -> None:
    """A cloud with the limit at zero by HECS is weak sun too, on battery power."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert limits(house) == [0.0]
    assert house.state("binary_sensor", "solar_limited") == "on"
    house.battery, house.pv, house.load = -2.0, 0.5, 2.5
    prices(house, "-0.05")
    await house.minutes(2)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert limits(house) == [0.0]


@pytest.mark.parametrize(
    ("limit", "given", "sold", "held"),
    [
        pytest.param(0.0, 2.0, 0.0, False, id="battery-gives"),
        pytest.param(0.3, 2.0, 0.15, False, id="battery-gives-and-a-little-noise"),
        pytest.param(0.0, 0.0, 0.0, True, id="control-battery-rests"),
        pytest.param(0.0, None, 0.0, True, id="control-battery-unknown"),
        pytest.param(0.0, 0.1, 0.0, True, id="control-meter-noise"),
        # The battery sells, so the limit is what holds the panels back.
        pytest.param(1.5, 2.0, 1.5, True, id="control-sells-at-the-limit"),
        pytest.param(0.0, 2.0, None, True, id="control-sold-unknown"),
    ],
)
async def test_lead_226_only_a_battery_that_covers_the_house_rules_the_limit_out(
    house: House, limit: float, given: float | None, sold: float | None, held: bool
) -> None:
    """A limit holds panels back at the limit, not in a house that takes all sun."""
    await house.start({"export_limit": limit})
    meters = replace(
        house.hub.data.meters,
        pv=0.5,
        load=2.5,
        soc=100.0,
        batt_in=0.0,
        batt_out=given,
        grid_in=0.0,
        grid_out=sold,
    )
    assert house.hub._throttled(meters) is held


# ------------------------------------------ lead-227: a watched car on dear power

CAR_TITLE = "The car charged at dearer times"
PEAK_TITLE = "Power bought at the dearest rate"


def evenings(ev: float = 0.0) -> list[HourRow]:
    """Eight days of 0.5 kW at rest, and a car that takes 7 kWh from 18:00 to 19:00.

    A car that HECS only watches is not in `ev`.
    """
    rows = saved_days(DAY, 8, load=0.5, grid_in=0.5)
    for row in rows[18::24]:
        row.load = row.grid_in = 7.5
        row.ev = ev
    return rows


def charges(rows: list[HourRow]) -> list[Session]:
    """What HECS keeps of each of those charges, at the peak price of 0.60."""
    return [
        Session(row.ts, row.ts + 3600.0, kwh=7.0, grid_kwh=7.0, cost=4.20)
        for row in reversed(rows[18::24])
    ]


async def look(
    house: House, storage: dict[str, Any], rows: list[HourRow], car: Any = WATCHED_CAR
) -> dict[str, float]:
    """The findings after eight such days, and what each is worth in a year."""
    await restart_with(house, storage, rows=rows, parts=[car])
    house.hub.cars["car"].sessions.closed = charges(rows)
    await house.hub.insight._look()
    assert house.written() == []  # HECS only watches this car
    return {f["title"]: f["yearly"] for f in house.hub.insight.listed()}


async def test_lead_227_a_watched_car_on_dear_power_is_a_finding(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """An owner learns that the car charges at the dear time, also in Watch only."""
    found = await look(house, hass_storage, evenings())
    # Each day 7 kWh x (0.60 - 0.08) = 3.64. In a year 3.64 x 365 = 1328.60.
    assert found.get(CAR_TITLE) == pytest.approx(1328.60, abs=0.01)


async def test_lead_227_the_dearest_rate_does_not_count_the_watched_car(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The finding for the house says that it leaves the car out, so it does."""
    found = await look(house, hass_storage, evenings())
    # The peak has six hours of 0.5 kWh: 3 x 0.52 = 1.56 a day, 569.40 in a year.
    assert found[PEAK_TITLE] == pytest.approx(569.40, abs=0.01)


async def test_lead_227_control_a_charge_that_the_rows_hold_counts_once(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Hours of 2.1.10 have the watched car in them. It is not counted again."""
    found = await look(house, hass_storage, evenings(ev=7.0))
    assert found[CAR_TITLE] == pytest.approx(1328.60, abs=0.01)
    assert found[PEAK_TITLE] == pytest.approx(569.40, abs=0.01)


async def test_lead_227_control_a_car_without_a_meter_says_nothing(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Without a power meter the charge is only a guess, and a guess is no finding."""
    guess = {**CAR}
    del guess["power"]
    car = {**WATCHED_CAR, "data": guess}
    found = await look(house, hass_storage, evenings(), car)
    assert CAR_TITLE not in found
