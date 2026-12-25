# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: weak sun behind a selling limit, Away then Guests, and a stop mid-replay."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import House
from .test_audit_clearn2_a import around_noon, sun_ratio_after
from .test_audit_clife_b import NO_BATTERY
from .test_curtail import limits, prices, sunny

# ------------------------------------------ lead-164: buying power under a small limit


@pytest.mark.parametrize("options", [{}, NO_BATTERY], ids=["full", "no-battery"])
async def test_lead_164_a_house_that_buys_power_has_weak_sun(
    house: House, options: dict[str, Any]
) -> None:
    """Panels that make less than the house uses are not held back by a limit of zero.

    By hand: 0.5 kW of sun and 2.5 kW of use, so the house buys 2 kW and sells none.
    """
    house.soc, house.battery, house.pv, house.load = 100.0, 0.0, 0.5, 2.5
    await around_noon(house, 62, {"export_limit": 0.0, **options})
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert {made for _, made, _ in house.hub.solar.recent} == {0.5}
    # Ten hours of it are 5 kWh where 30 was forecast. That has to teach something.
    assert sun_ratio_after(house) < 0.9


async def test_lead_164_the_same_while_hecs_has_stopped_the_selling(
    hass: HomeAssistant, house: House
) -> None:
    """A cloud with the limit at zero by HECS is weak sun too, once the house buys."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert limits(house) == [0.0]
    assert house.state("binary_sensor", "solar_limited") == "on"
    house.battery, house.pv, house.load = 0.0, 0.5, 2.5  # the battery is kept
    prices(house, "-0.05")
    await house.minutes(2)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert limits(house) == [0.0]


@pytest.mark.parametrize(
    ("limit", "bought", "sold", "held"),
    [
        pytest.param(0.0, 2.0, 0.0, False, id="buys"),
        pytest.param(0.3, 2.0, 0.15, False, id="buys-with-a-little-noise"),
        pytest.param(0.0, 0.0, 0.0, True, id="control-in-balance"),
        pytest.param(0.0, 0.1, 0.0, True, id="control-meter-noise"),
        # Three wires that are counted apart: one sells at the limit, another buys.
        pytest.param(1.5, 1.0, 1.5, True, id="control-sells-and-buys"),
        # What is sold is not known, and unknown is not nothing.
        pytest.param(0.0, 2.0, None, True, id="control-sold-unknown"),
        pytest.param(5.0, 0.0, 1.5, False, id="control-under-the-limit"),
    ],
)
async def test_lead_164_only_a_house_that_sells_nothing_and_buys_rules_the_limit_out(
    house: House, limit: float, bought: float, sold: float | None, held: bool
) -> None:
    """A limit holds the panels back at the limit, not in a house that only buys."""
    await house.start({"export_limit": limit})
    hub = house.hub
    meters = replace(
        hub.data.meters, pv=0.5, load=2.5, soc=100.0, grid_in=bought, grid_out=sold
    )
    assert hub._throttled(meters) is held
