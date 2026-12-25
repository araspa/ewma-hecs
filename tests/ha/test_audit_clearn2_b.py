# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: shade that is in the measured sun already is not counted again."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at

DAY = date(2026, 6, 10)

# ----------------------------------------------- lead-79: shade that is measured already


async def shaded_roof(house: House) -> None:
    """One in the morning. A tree halves the sun at four in the afternoon.

    Every day of the last week made 4 kWh in each hour from noon to four, and 2 kWh in
    the hour after that. HECS learned the shade while there still was a forecast.
    """
    await house.start({"plan": FLAT, "open_meteo": False, "arrays": []})
    hub = house.hub
    for back in range(1, 8):
        for hour in range(12, 17):
            ts = int(at(f"{DAY - timedelta(days=back)}T{hour}:00").timestamp())
            pv = 2.0 if hour == 16 else 4.0
            hub.ledger.rows[ts] = HourRow(ts=ts, pv=pv, load=0.5, seconds=3600.0)
    for hour, learner in enumerate(hub.solar.shade.hours):
        learner.value, learner.n = 0.5 if hour == 16 else 1.0, 10


def sun_at(house: House, when: str) -> float:
    """The expected solar power in the half hour of the plan that starts then."""
    slots = house.hub.build_slots(dt_util.utcnow().timestamp())
    slot = next(s for s in slots if s.start == at(when))
    return slot.pv / slot.hours


@pytest.mark.parametrize("ended", [False, True])
async def test_lead_79_real_production_is_not_shaded_again(
    house: House, ended: bool
) -> None:
    """What the panels really made was made in the shade, so it stands as it is."""
    await shaded_roof(house)
    if ended:  # a forecast that stopped yesterday is no forecast either
        first = int(at("2026-06-09T12:00").timestamp())
        table = {first + i * 1800: 2.0 for i in range(10)}
        house.hub.forecasts.solar = {"stopped": table}
    assert list(house.hub.solar_by_provider()) == ["history"]
    assert sun_at(house, "2026-06-10T16:00") == pytest.approx(2.0)
    assert sun_at(house, "2026-06-10T12:00") == pytest.approx(4.0)


async def test_lead_79_control_a_real_forecast_is_still_shaded(house: House) -> None:
    """A forecast that does not know the tree gets the shade HECS learned."""
    await shaded_roof(house)
    first = int(at("2026-06-10T12:00").timestamp())
    table = {first + i * 1800: 2.0 for i in range(10)}
    house.hub.forecasts.solar = {"sky": table}  # 4 kW from noon to five
    # 5 x 4 = 20 kWh becomes 4 x 4 + 2 = 18, and the day keeps its 20 kWh:
    # 2 x 20 / 18 = 2.222 at four and 4 x 20 / 18 = 4.444 at noon.
    assert sun_at(house, "2026-06-10T16:00") == pytest.approx(2.222, abs=0.001)
    assert sun_at(house, "2026-06-10T12:00") == pytest.approx(4.444, abs=0.001)
