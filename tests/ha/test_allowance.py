# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A daily limit on a price period, inside Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs import assist

from .common import TOU, House, at

FREE: dict[str, Any] = {
    "plan_type": "tou",
    "plan_name": "Free hours",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [
        {
            "name": "Free",
            "rate": 0.0,
            "start": "01:00",
            "end": "04:00",
            "days": "all",
            "months": [],
            "direction": "import",
            "limit": 2.0,
        }
    ],
}


async def _start(house: House, plan: dict[str, Any]) -> None:
    house.load, house.pv, house.soc = 4.0, 0.0, 5.0
    await house.start(options={"plan": plan})


async def test_price_changes_when_the_limit_is_used(house: House) -> None:
    """The price is the period's price until 2 kWh, then the normal rate."""
    await _start(house, FREE)
    assert float(house.state("sensor", "price")) == 0.0
    await house.minutes(15)
    used = house.attributes("sensor", "price")["daily_limits"][0]
    assert used["period"] == "Free"
    assert used["limit_kwh"] == 2.0
    assert used["used_kwh"] == pytest.approx(1.0, abs=0.1)
    assert used["left_kwh"] == pytest.approx(1.0, abs=0.25)
    await house.minutes(30)
    assert float(house.state("sensor", "price")) == pytest.approx(0.30)
    assert house.attributes("sensor", "price")["daily_limits"][0]["left_kwh"] == 0
    # Two of the three kWh bought were free.
    assert float(house.state("sensor", "cost_today")) == pytest.approx(1.30, abs=0.05)


async def test_the_use_is_kept_over_a_restart(house: House) -> None:
    """A restart must not put the whole limit back on offer."""
    await _start(house, FREE)
    await house.minutes(45)
    before = house.attributes("sensor", "price")["daily_limits"][0]
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    after = house.attributes("sensor", "price")["daily_limits"][0]
    assert after["used_kwh"] >= before["used_kwh"] - 0.05
    assert after["left_kwh"] == 0
    assert float(house.state("sensor", "price")) == pytest.approx(0.30)


async def test_without_a_limit_nothing_is_added(house: House) -> None:
    """A plan with no limit has no new attribute and keeps its price."""
    await _start(house, TOU)
    await house.minutes(5)
    assert "daily_limits" not in house.attributes("sensor", "price")
    assert house.hub.ledger.drawn == {}


async def test_best_time_counts_what_the_house_takes_of_the_limit(
    house: House,
) -> None:
    """A run in the free period is not free when the house uses the whole limit."""
    house.load, house.pv = 4.0, 0.0
    await house.start(options={"plan": FREE, "has_solar": False, "has_battery": False})
    await house.jump(at("2026-06-11T00:00"))
    await house.minutes(5)
    planned = house.hub.data.plan.slots
    taken = sum(s.grid_in for s in planned if 1 <= dt_util.as_local(s.start).hour < 4)
    assert taken > 4  # 2.25 kWh in each of two nights, past the 2 kWh of each
    answer = await house.call("hecs.best_time", minutes=60, power=2.0)
    assert answer["cost"] == pytest.approx(0.60, abs=0.01)
    assert answer["cost_if_started_now"] == pytest.approx(0.60, abs=0.01)
    await house.jump(at("2026-06-11T01:00"))
    now = house.hub.best_time(60, 2.0, None)
    assert now["cost_if_started_now"] == pytest.approx(0.60, abs=0.01)


async def test_the_cheapest_hours_answer_counts_the_limit(house: House) -> None:
    """One more kWh in a free period that the plan fills costs the normal rate."""
    house.load, house.pv = 4.0, 0.0
    await house.start(options={"plan": FREE, "has_solar": False, "has_battery": False})
    await house.jump(at("2026-06-11T00:00"))
    await house.minutes(5)
    found = assist.cheapest_hours(house.hub, 2.0)
    assert found["price_then"] == pytest.approx(0.30)
