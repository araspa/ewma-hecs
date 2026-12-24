# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A public holiday in the history that HECS reads at its first start."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import GRID, House, at
from .test_audit_clife_b import MONDAY, NO_BATTERY, WEEKDAYS, WORKDAY, add_workday
from .test_backfill import add_statistics


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


@pytest.mark.parametrize(
    ("off", "learned", "cost"),
    [
        # Monday used 24 x 3 kWh: 9 hours at 0.20 and 15 at 0.60, so 5.40 + 27.00.
        pytest.param([], (2, 0), 32.40, id="ordinary_monday_control"),
        # A holiday is a rest day, and all of its 72 kWh cost 0.20.
        pytest.param([MONDAY], (1, 1), 14.40, id="holiday"),
    ],
)
async def test_judge_15_a_past_holiday_is_learned_as_a_rest_day(
    hass: HomeAssistant,
    house: House,
    off: list[date],
    learned: tuple[int, int],
    cost: float,
) -> None:
    """A weekday holiday in the history teaches the rest-day use, at weekend prices.

    HECS starts on Wednesday. Monday used 3 kW all day and Tuesday 1 kW.
    """
    monday = int(at("2026-06-08T00:00").timestamp())
    tuesday, wednesday = monday + 86400, monday + 2 * 86400
    use = dict.fromkeys(range(monday, tuesday, 3600), 3000.0)
    use |= dict.fromkeys(range(tuesday, wednesday, 3600), 1000.0)
    await add_statistics(hass, GRID, "W", use)
    add_workday(house, *off)
    await house.start(
        {
            **NO_BATTERY,
            "has_solar": False,
            "solar_power": [],
            "plan": WEEKDAYS,
            "workday": WORKDAY,
        }
    )
    model, rows = house.hub.load_model, house.hub.ledger.rows
    assert model.days_learned == 2
    assert (model.work[12].n, model.rest[12].n) == learned
    paid = sum(rows[ts].cost for ts in range(monday, tuesday, 3600))
    assert paid == pytest.approx(cost, abs=0.01)
