# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS knows after a restart."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.core import ServiceCall, SupportsResponse

from .common import House, at
from .insight_helpers import reload, restart_with, saved_day

WORKDAY = "binary_sensor.test_workday"
MONDAY = date(2026, 6, 8)

# 0.60 on weekdays from 07:00 to 22:00, and 0.20 at any other time.
WEEKDAYS: dict[str, Any] = {
    "plan_type": "tou",
    "plan_name": "Test plan",
    "base_rate": 0.20,
    "export_rate": 0.0,
    "supply": 1.0,
    "windows": [
        {
            "name": "Day",
            "rate": 0.60,
            "start": "07:00",
            "end": "22:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        }
    ],
}
NO_BATTERY: dict[str, Any] = {
    "has_battery": False,
    "battery_power": [],
    "battery_soc": None,
}


def add_workday(house: House, *off: date) -> None:
    """A pretend Workday integration that knows these weekdays off."""

    async def check(call: ServiceCall) -> dict[str, Any]:
        day = date.fromisoformat(str(call.data["check_date"]))
        return {WORKDAY: {"workday": day.weekday() < 5 and day not in off}}

    house.hass.services.async_register(
        "workday", "check_date", check, supports_response=SupportsResponse.ONLY
    )


# ------------------------------------------------------------------ life-07


@pytest.mark.parametrize(
    ("off", "price"),
    [
        pytest.param([], 0.60, id="ordinary_monday_control"),
        pytest.param([MONDAY], 0.20, id="holiday"),
    ],
)
async def test_life_07_a_holiday_keeps_its_price_over_a_reload(
    house: House, off: list[date], price: float
) -> None:
    """A public holiday has weekend prices, also in the first hour after a reload."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))
    add_workday(house, *off)
    house.load, house.soc = 2.0, 0.0
    await house.start({**NO_BATTERY, "plan": WEEKDAYS, "workday": WORKDAY})
    await house.tick()
    assert float(house.state("sensor", "price")) == price
    house.freezer.tick(60)
    house.report()
    await reload(house)
    await house.minutes(6)
    assert float(house.state("sensor", "price")) == price
    # All of it was bought at one price, before and after the reload.
    rows = house.hub.ledger.rows.values()
    kwh = sum(r.grid_in for r in rows)
    assert kwh > 0.2
    assert sum(r.cost for r in rows) == pytest.approx(kwh * price, abs=0.001)


async def test_life_07_workday_counts_as_soon_as_it_is_chosen(house: House) -> None:
    """An owner who picks Workday on a holiday sees the holiday's price at once."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))
    add_workday(house, MONDAY)
    entry = await house.start({**NO_BATTERY, "plan": WEEKDAYS})
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.60
    house.hass.config_entries.async_update_entry(
        entry, options={**entry.options, "workday": WORKDAY}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.20


@pytest.mark.parametrize("error", [RuntimeError, KeyError, ValueError])
async def test_life_07_a_workday_with_a_fault_does_not_stop_the_start(
    house: House, error: type[Exception]
) -> None:
    """HECS starts and uses the weekday price when Workday cannot answer."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))

    async def broken(_call: ServiceCall) -> dict[str, Any]:
        raise error("a bug")

    house.hass.services.async_register(
        "workday", "check_date", broken, supports_response=SupportsResponse.ONLY
    )
    await house.start({**NO_BATTERY, "plan": WEEKDAYS, "workday": WORKDAY})
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.60


@pytest.mark.parametrize(
    ("off", "energy"),
    [
        # 24 hours of 1 kWh: 9 at 0.20 and 15 at 0.60, or all 24 at 0.20.
        pytest.param([], 10.80, id="ordinary_monday_control"),
        pytest.param([MONDAY], 4.80, id="holiday"),
    ],
)
async def test_life_07_a_holiday_earlier_in_the_month_keeps_its_price(
    house: House, hass_storage: dict[str, Any], off: list[date], energy: float
) -> None:
    """After a restart on Friday, Monday's holiday still has weekend prices.

    The battery ran the house on that day, so what it saved depends on the price.
    """
    house.freezer.move_to(at("2026-06-12T00:05:10"))
    add_workday(house, *off)
    house.load = 0.0
    monday = saved_day(MONDAY, load=1.0, batt_out=1.0)
    await restart_with(house, hass_storage, rows=monday, plan=WEEKDAYS, workday=WORKDAY)
    month = house.hub.data.month
    assert month.no_battery - month.supply == pytest.approx(energy, abs=0.01)


