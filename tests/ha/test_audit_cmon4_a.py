# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The bill of a month with days that nobody measured."""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at

BARE = {"has_battery": False, "has_solar": False}


# The hours measured, counted from 3 June 00:00, 1 kWh at 0.30 each. The bill of June
# is made on 5 June at 09:00. The four days before it cost 1.00 each, and 5 June too
# once it has a reading.
@pytest.mark.parametrize(
    ("hours", "supply", "cost", "missing"),
    [
        # Nothing on 1 and 2 June, but HECS measured in May: 57 x 0.30 = 17.10.
        pytest.param([*range(-96, -48), *range(57)], 5.0, 22.10, 48.0, id="the-1st"),
        # Nothing since 3 June 12:00: 60 x 0.30 = 18.00.
        pytest.param(range(-96, 12), 4.0, 22.00, 45.0, id="still-going-on"),
        # HECS began on 3 June: 57 x 0.30, and nothing for the days before it.
        pytest.param(range(57), 3.0, 20.10, 48.0, id="control-a-new-home"),
        # 105 x 0.30 = 31.50.
        pytest.param(range(-96, 57), 5.0, 36.50, 0.0, id="control-all-measured"),
    ],
)
async def test_lead_151_days_without_readings_keep_their_supply_charge(
    house: House, hours: Iterable[int], supply: float, cost: float, missing: float
) -> None:
    """The daily charge of a day is due, also when the outage has no hour after it."""
    await house.start({**BARE, "plan": FLAT})
    day = int(at("2026-06-03T00:00").timestamp())
    stamps = [day + hour * 3600 for hour in hours]
    house.hub.ledger.rows = {
        ts: HourRow(ts=ts, load=1.0, grid_in=1.0, cost=0.30, seconds=3600.0)
        for ts in stamps
    }
    data = house.hub.data
    house.hub._money(at("2026-06-05T09:00"), data)
    assert data.month is not None
    assert data.month.missing_hours == pytest.approx(missing)
    assert data.month.supply == pytest.approx(supply)
    assert data.month.actual == pytest.approx(cost)
    assert house.written() == []


async def test_lead_151_a_day_without_any_hour_still_shows_no_cost(
    house: House,
) -> None:
    """Control: with nothing measured today, the cost of today is not known."""
    await house.start({**BARE, "plan": FLAT})
    ts = int(at("2026-06-04T12:00").timestamp())
    house.hub.ledger.rows = {ts: HourRow(ts=ts, grid_in=1.0, cost=0.30, seconds=3600)}
    data = house.hub.data
    house.hub._money(at("2026-06-05T09:00"), data)
    assert data.today is not None
    assert data.today.days == 0
    assert data.today.supply == 0.0
    assert data.today.missing_hours == pytest.approx(9.0)
