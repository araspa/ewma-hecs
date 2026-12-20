# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Top saving: the change worth the most money, found in the house's own weeks."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.const import STATE_UNKNOWN

from .common import House
from .insight_helpers import restart_with, saved_days

DAY = date(2026, 6, 9)  # the last whole day before the house fixture's Wednesday
# The car takes 0.6 of each 1 kWh hour, every hour, bought at any price.
CAR_ALL_DAY = {"load": 1.0, "ev": 0.6, "grid_in": 1.0}


async def test_unknown_until_a_week(house: House, hass_storage: dict[str, Any]) -> None:
    """Five days are too few to say anything about money."""
    await house.start()
    assert house.state("sensor", "top_saving") == STATE_UNKNOWN
    rows = saved_days(DAY, 5, **CAR_ALL_DAY)
    await restart_with(house, hass_storage, rows=rows)
    await house.tick()
    assert house.state("sensor", "top_saving") == STATE_UNKNOWN
    attrs = house.attributes("sensor", "top_saving")
    assert (attrs["insights"], attrs["days"]) == ([], 5)


async def test_the_biggest_saving_with_money_written_in(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A car that charges at dear times is named, with dollars in the words."""
    rows = saved_days(DAY, 8, **CAR_ALL_DAY)
    await restart_with(house, hass_storage, rows=rows)
    await house.tick()
    attrs = house.attributes("sensor", "top_saving")
    assert attrs["days"] == 8
    found = attrs["insights"]
    assert 1 <= len(found) <= 3
    assert house.state("sensor", "top_saving") == found[0]["title"]
    titles = [f["title"] for f in found]
    assert "The car charged at dearer times" in titles
    for item in found:
        assert "{money}" not in item["detail"] + item["action"]
        assert item["yearly"] > 0
    car = found[titles.index("The car charged at dearer times")]
    assert "$" in car["detail"]
    yearly = car["yearly"]
    assert f"${yearly:.2f}" in car["detail"]


async def test_nothing_stands_out(house: House, hass_storage: dict[str, Any]) -> None:
    """A house that buys nothing gets a plain line, not a made-up saving."""
    rows = saved_days(DAY, 8, load=0.5, pv=0.5)
    await restart_with(house, hass_storage, rows=rows)
    await house.tick()
    assert house.state("sensor", "top_saving") == "Nothing stands out"
    assert house.attributes("sensor", "top_saving")["insights"] == []


async def test_looked_at_again_each_morning(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The savings are worked out once a day, at 05:00, not on every update."""
    rows = saved_days(DAY, 8, **CAR_ALL_DAY)
    await restart_with(house, hass_storage, rows=rows)
    await house.tick()
    insight = house.hub.insight
    first = insight._looked_for
    await house.minutes(60)
    assert insight._looked_for == first
    await house.minutes(3 * 60 + 2)  # past 05:00
    assert insight._looked_for == DAY.replace(day=10)
