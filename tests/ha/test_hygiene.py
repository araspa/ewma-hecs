# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Bad readings kept away from the plan: spikes, quiet meters and old prices."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.hecs.guard import PRICE_OLD

from .common import FLAT, GRID, House

PRICE = "sensor.test_price"
LIVE: dict[str, Any] = {
    "plan_type": "live",
    "plan_name": "Live plan",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [],
    "live_import": PRICE,
}


async def test_a_spike_is_not_believed(hass: HomeAssistant, house: House) -> None:
    await house.start({"plan": FLAT})
    await house.minutes(5)
    house.silent = True
    hass.states.async_set(GRID, "40000", {"unit_of_measurement": "W"})
    await house.tick()
    assert house.hub.data.meters.grid_in is not None
    assert house.hub.data.meters.grid_in < 5
    assert house.hub.guard.refused()["grid_in"] == 1
    house.silent = False
    await house.tick()
    assert house.hub.data.meters.grid_in < 5


async def test_quiet_meters_are_unknown_and_said(
    hass: HomeAssistant, house: House
) -> None:
    await house.start({"plan": FLAT})
    await house.tick()
    house.silent = True
    await house.minutes(17)
    problems = house.hub.data.problems
    assert problems["stale_grid"].startswith("The grid meter has not reported for ")
    assert problems["stale_grid"].endswith(" minutes.")
    assert "stale_battery" in problems
    # Night: a sleeping solar inverter is not a fault.
    assert "stale_solar" not in problems
    assert house.hub.data.meters.grid_in is None
    house.silent = False
    await house.tick(2)
    problems = house.hub.data.problems
    assert "stale_grid" not in problems
    assert house.hub.data.meters.grid_in is not None


async def test_a_level_quiet_for_hours_is_said(
    hass: HomeAssistant, house: House
) -> None:
    await house.start({"plan": FLAT})
    await house.tick()
    house.silent = True
    await house.tick(14, seconds=1800)
    assert house.hub.data.problems["stale_soc"] == (
        "The battery level has not reported for 7 hours."
    )


async def test_an_old_live_price_is_not_acted_on(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "0.20")
    await house.start({"plan": LIVE})
    assert float(house.state("sensor", "price")) == 0.20
    await house.tick(50, seconds=120)
    assert house.hub.data.problems["price"] == PRICE_OLD
    assert float(house.state("sensor", "price")) == 0.30
    hass.states.async_set(PRICE, "0.20", force_update=True)
    await house.tick()
    assert "price" not in house.hub.data.problems
    assert float(house.state("sensor", "price")) == 0.20


async def test_a_price_that_is_away_keeps_the_old_rule(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "unavailable")
    await house.start({"plan": LIVE})
    await house.tick(50, seconds=120)
    assert house.hub.data.problems["price"] != PRICE_OLD
