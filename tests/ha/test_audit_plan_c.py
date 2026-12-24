# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a day or a month with missing readings may say about sun and demand."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .test_learning import saved_day, start_with
from .test_x2_demand import with_demand

DAY = date(2026, 6, 10)  # a Wednesday
SUN_HOURS = range(7, 17)  # ten hours


def sun_day(gone: set[int]) -> list[HourRow]:
    """A day with 2 kWh of sun in each of ten hours, and no rows for some hours."""
    rows = [
        (dt_util.as_local(dt_util.utc_from_timestamp(row.ts)).hour, row)
        for row in saved_day(DAY, load=1.0, grid_in=1.0)
    ]
    return [
        replace(row, pv=2.0 if hour in SUN_HOURS else 0.0)
        for hour, row in rows
        if hour not in gone
    ]


def morning() -> dict[str, Any]:
    """A forecast that is exactly right: 2 kWh in each of the ten hours, 20 in all."""
    return {
        "day": DAY.isoformat(),
        "fair": True,
        "total": 20.0,
        "tables": {"test": {str(hour): 2.0 for hour in SUN_HOURS}},
    }


def watch(house: House, start: str, minutes: int, kw: float | None) -> None:
    """Give the demand meter one grid reading a minute, without a full update."""
    meters = replace(house.hub.data.meters, grid_in=kw)
    for minute in range(minutes + 1):
        moment = at(start) + timedelta(minutes=minute)
        house.hub.foresight.watch(moment.timestamp(), meters)


# -------------------------------------------------- lead-06 and learn-01: the sun


# Three sun hours have no row: 7 x 2 = 14 of 20 kWh is left, in 21 good hours.
# False in the list is a day on which the sun gave at least what was planned on.
@pytest.mark.parametrize(
    ("gone", "counted"),
    [
        ({7, 8, 9}, []),
        ({14, 15, 16}, []),
        pytest.param({0, 1, 2}, [False], id="control-night"),
        pytest.param(set(), [False], id="control-whole"),
    ],
)
async def test_lead_06_missing_hours_at_the_edge_of_the_sun(
    house: House, gone: set[int], counted: list[bool]
) -> None:
    """A day whose first or last sun hours were not measured is not a forecast miss."""
    await house.start()
    house.hub.morning = morning()
    house.hub.foresight.end_of_day(DAY, sun_day(gone))
    assert house.hub.foresight.caution.recent == counted


# The control is test_x2_caution.py::test_it_is_learned_at_midnight: a whole day counts.
async def test_learn_01_midnight_skips_a_day_without_its_morning(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """At midnight a day without its morning sun does not teach HECS to be careful."""
    house.freezer.move_to(at("2026-06-10T23:58"))
    await start_with(house, hass_storage, sun_day({7, 8, 9}))
    house.hub.morning = morning()
    await house.minutes(3)
    assert house.hub._day == date(2026, 6, 11)  # the day was closed
    assert house.hub.foresight.caution.days == 0


# ---------------------------------------------------------- money-07: last month


# 1 kW until 23:30 on 30 June, then 6 kW until midnight. 6 kW x 0.50 x 30 days is 90.
@pytest.mark.parametrize(
    ("until", "kw", "cost"),
    [("00:00", 6.0, 90.0), pytest.param("23:30", 1.0, 15.0, id="control-window-over")],
)
async def test_money_07_the_last_half_hour_counts_for_last_month(
    house: House, until: str, kw: float, cost: float
) -> None:
    """The half hour that ends at midnight on the last day belongs to that month."""
    house.freezer.move_to(at("2026-06-30T22:50"))
    await house.start(with_demand(demand_start="18:00", demand_end=until))
    watch(house, "2026-06-30T23:00", 29, 1.0)
    watch(house, "2026-06-30T23:30", 31, 6.0)
    await house.jump(at("2026-07-01T00:05"))
    assert house.attributes("sensor", "demand_peak")["last_month_kw"] == pytest.approx(
        kw
    )
    last = house.hub.foresight.last_month
    assert last is not None
    assert last["month"] == "2026-06"
    assert last["cost"] == pytest.approx(cost)


# ------------------------------------------------- money-06: nothing measured yet


async def test_money_06_no_half_hour_measured_is_not_zero(house: House) -> None:
    """Without one measured half hour the peak and its cost are unknown, not nothing."""
    house.freezer.move_to(at("2026-06-30T09:50"))
    await house.start(with_demand())
    watch(house, "2026-06-30T10:00", 35, None)
    view = house.hub.foresight.demand_view(at("2026-06-30T10:35").timestamp())
    await house.jump(at("2026-06-30T10:36"))
    assert house.state("sensor", "demand_peak") == "unknown"
    assert house.state("sensor", "demand_cost") == "unknown"
    # The next half hour was not read either. The owner's aim still holds.
    assert view["block"] is None
    assert view["projected"] is None
    assert view["limit"] == 2.0
    # A month without one measured half hour is unknown, not free.
    await house.jump(at("2026-07-01T09:00"))
    assert house.hub.foresight.last_month is None


async def test_money_06_a_measured_zero_is_shown_and_kept(house: House) -> None:
    """Control: a half hour that bought nothing is a real zero, also after a restart."""
    house.freezer.move_to(at("2026-06-10T09:50"))
    house.battery, house.load = 0.0, 0.0
    entry = await house.start(with_demand())
    watch(house, "2026-06-10T10:00", 35, 0.0)
    view = house.hub.foresight.demand_view(at("2026-06-10T10:35").timestamp())
    assert view["block"] == 0
    assert view["projected"] == 0
    await house.jump(at("2026-06-10T10:36"))
    assert float(house.state("sensor", "demand_peak")) == 0
    assert float(house.state("sensor", "demand_cost")) == 0
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert float(house.state("sensor", "demand_peak")) == 0


# Older versions saved 0.0 both for "nothing measured" and for "bought nothing".
@pytest.mark.parametrize(
    ("saved", "peak", "cost"),
    [(0.0, None, None), pytest.param(3.0, 3.0, 45.0, id="control-above-zero")],
)
async def test_money_06_a_peak_saved_by_an_older_version(
    house: House, saved: float, peak: float | None, cost: float | None
) -> None:
    """A saved peak above zero was measured. A saved zero may just mean unknown."""
    house.freezer.move_to(at("2026-06-10T09:00"))
    await house.start(with_demand())
    foresight = house.hub.foresight
    foresight.load({"demand": {"peak": saved, "month": "2026-06"}})
    view = foresight.demand_view(at("2026-06-10T09:00").timestamp())
    assert view["peak"] == peak
    assert view["cost"] == cost  # 3 kW x 0.50 x 30 days is 45


# ------------------------------------------------------- money-14: public holidays


# 3 kW from 10:00 to 10:30, in a weekday window from 10:00 to 14:00. An ordinary
# Wednesday sets a peak of 3 kW and a holiday sets none.
@pytest.mark.parametrize("holiday", [True, False])
async def test_money_14_a_holiday_is_no_weekday_for_the_demand_charge(
    house: House, holiday: bool
) -> None:
    """Public holidays count as weekend days for the demand charge, as for prices."""
    house.freezer.move_to(at("2026-06-10T09:50"))
    await house.start(with_demand(demand_days="weekdays"))
    house.hub.holidays = {DAY: holiday}
    house.hub.replan()
    await house.tick()
    planned = [s for s in house.hub.slots if s.peak_kw > 0 and s.start.date() == DAY]
    assert bool(planned) is not holiday
    watch(house, "2026-06-10T10:00", 30, 3.0)
    tracker = house.hub.foresight.demand
    assert tracker is not None
    assert tracker.peak == pytest.approx(0.0 if holiday else 3.0)
