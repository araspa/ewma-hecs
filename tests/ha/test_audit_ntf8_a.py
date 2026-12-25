# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Voice answers, money attributes and the note beside the cheapest plan."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import assist

from .common import House
from .test_audit_plan6_b import between_losses

# ----------------------------- haeo-core-i1: sun that is not sold is free to use


@pytest.mark.parametrize(
    ("options", "control", "price"),
    [
        # HECS stops the selling below zero, so this sun earns nothing: it is free.
        pytest.param({}, True, 0.0, id="selling-stopped"),
        # Watch only stops nothing. Each kWh used saves the 0.10 that selling costs.
        pytest.param({"watch_only": True}, False, -0.10, id="control-watch-only"),
    ],
)
async def test_haeo_core_i1_cheapest_hours_counts_sun_that_is_not_sold_as_free(
    hass: HomeAssistant,
    house: House,
    options: dict[str, Any],
    control: bool,
    price: float,
) -> None:
    """A price below zero is not quoted for sun that HECS does not sell."""
    await between_losses(hass, house, **options)
    if control:
        await house.control()
    await house.minutes(12)
    found = assist.cheapest_hours(house.hub, 1.0)
    assert found["on_spare_sun"]
    assert str(found["price_then"]) == str(price)
