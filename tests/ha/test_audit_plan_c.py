# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a day or a month with missing readings may say about sun and demand."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .test_learning import saved_day, start_with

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
