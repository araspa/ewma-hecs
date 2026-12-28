# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery and a car on bought power, while Amber's demand window is unknown."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import FRONIUS, HOLDING, NORMAL, House, at, hours
from .test_amber_demand_window_silent import modes
from .test_amber_silent_battery import away
from .test_cars import Charger, begin
from .test_prices import DEMAND, LIVE, PRICE, SHAPES, amber

KEPT = "Keeping the battery for the house while Test car charges"


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.mark.parametrize("silent", [True, False], ids=["silent", "control"])
async def test_no_hold_for_a_car_while_nobody_knows_the_window(
    hass: HomeAssistant, house: House, sky: Any, car: Charger, silent: bool
) -> None:
    """After 15 minutes without an answer the battery runs the house again, once."""
    amber(hass)
    hass.states.async_set(DEMAND, "off")
    start = at("2026-06-11T00:00")
    rows = [
        (start + hours(h), start + hours(h + 1), 0.08 if h < 6 else 0.60)
        for h in range(30)
    ]
    hass.states.async_set(PRICE, "0.08", SHAPES["amber"](rows))
    await house.add_inverter()
    plan = {**LIVE, "live_import": PRICE}
    await begin(house, "2026-06-11T00:02", "now", plan=plan, options=FRONIUS)
    await house.minutes(6)
    assert car.on, house.state("sensor", "car_car_status")
    assert house.state("sensor", "why") == KEPT
    assert modes(house) == [HOLDING]
    if silent:
        away(hass, DEMAND)
    await house.tick(10, 120)
    assert car.on
    assert modes(house) == ([HOLDING, NORMAL] if silent else [HOLDING])
    assert (house.state("sensor", "why") == KEPT) is not silent
