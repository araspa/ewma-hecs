# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of day one: a car that charged somewhere else is not taken off house use."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import HourRow

from .common import GRID, House, at
from .test_audit_coord_energy_history import CAR_POWER, NO_BATTERY, NO_SOLAR, car, past
from .test_backfill import add_statistics

CHARGER = {"switch": "input_boolean.test_charger"}


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


def row_at(house: House, hour: int) -> HourRow | None:
    """The saved hour of 5 June that starts at this local hour."""
    return house.hub.ledger.rows.get(int(at(f"2026-06-05T{hour:02}:00").timestamp()))


@pytest.mark.parametrize("home", [True, False], ids=["control", "away"])
async def test_lead_03_charging_away_is_not_taken_off_house_use(
    hass: HomeAssistant, house: House, home: bool
) -> None:
    """Power a car took somewhere else never passed the house meter."""
    # By hand: the house uses 1.0 kW all day. The car takes 7.0 kW from 00:00 to
    # 02:00. At home the grid meter reads 8.0 then, away it stays at 1.0.
    night = range(2)
    await add_statistics(
        hass, GRID, "kW", past(lambda h: 8.0 if home and h in night else 1.0)
    )
    await add_statistics(
        hass, CAR_POWER, "kW", past(lambda h: 7.0 if h in night else 0.0)
    )
    await house.start({**NO_BATTERY, **NO_SOLAR}, [car(**CHARGER)])
    row = row_at(house, 1)
    assert row is not None
    assert row.base_load == pytest.approx(1.0)
    assert row.ev == pytest.approx(7.0 if home else 0.0)
    expected = house.hub.expected_load(at("2026-06-11T01:00"))
    assert expected == pytest.approx(1.0, abs=0.15)


async def test_lead_03_an_hour_that_may_hold_part_of_a_charge_teaches_nothing(
    hass: HomeAssistant, house: House
) -> None:
    """A car that took more than the whole house leaves a big house use in doubt."""
    # By hand: 5.0 kW cannot hold all of 7.0 kW, but it can hold a part of it, from
    # a car that came home halfway. So house use is neither 0 nor surely 5.0 kW.
    night = range(2)
    await add_statistics(hass, GRID, "kW", past(lambda h: 5.0 if h in night else 1.0))
    await add_statistics(
        hass, CAR_POWER, "kW", past(lambda h: 7.0 if h in night else 0.0)
    )
    await house.start({**NO_BATTERY, **NO_SOLAR}, [car(**CHARGER)])
    row, day = row_at(house, 1), row_at(house, 12)
    assert row is not None
    assert day is not None
    assert not house.hub.use_known(row)
    assert house.hub.use_known(day)


async def test_lead_03_a_charger_that_reads_a_little_high_is_still_at_home(
    hass: HomeAssistant, house: House
) -> None:
    """Two meters never agree to the watt, so a small excess is no trip away."""
    # By hand: the car reads 7.2 kW and the house 7.0 kW, 3 % apart.
    night = range(2)
    await add_statistics(hass, GRID, "kW", past(lambda h: 7.0 if h in night else 1.0))
    await add_statistics(
        hass, CAR_POWER, "kW", past(lambda h: 7.2 if h in night else 0.0)
    )
    await house.start({**NO_BATTERY, **NO_SOLAR}, [car(**CHARGER)])
    row = row_at(house, 1)
    assert row is not None
    assert row.ev == pytest.approx(7.0)
