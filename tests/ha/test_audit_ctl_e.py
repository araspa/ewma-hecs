# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""When the message about a price below zero names the end of it."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import PUSH_NEGATIVE_PRICE

from .common import House, at, hours
from .test_curtail import FEED, LIVE, PRICE
from .test_push import Mobile, chosen
from .test_push_wiring import told

# ------------------------------------------------ the end of a price below zero


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


def half_hours(rates: list[float]) -> dict[str, Any]:
    """A price list that starts at 12:00, one price for each half hour."""
    noon = at("2026-06-10T12:00")
    return {
        "prices": [
            {
                "start": (noon + hours(i / 2)).isoformat(),
                "end": (noon + hours(i / 2 + 0.5)).isoformat(),
                "price": rate,
            }
            for i, rate in enumerate(rates)
        ]
    }


@pytest.mark.parametrize(
    ("rates", "until"),
    [
        # Only the price now. The one after it is the plan's fallback of 0.30.
        ([], "the price changes"),
        # Below zero to the end of the list at 13:00. Nobody knows what comes next.
        ([-0.05, -0.02], "the price changes"),
        # The list says 0.10 from 13:00.
        ([-0.05, -0.02, 0.10], "13:00"),
    ],
)
async def test_gapcoord_06_only_a_known_price_ends_the_price_below_zero(
    house: House, phone: Mobile, rates: list[float], until: str
) -> None:
    """The message names a time only when the price from that time on is known."""
    house.freezer.move_to(at("2026-06-10T12:05:10"))
    house.hass.states.async_set(PRICE, "-0.05", half_hours(rates))
    house.hass.states.async_set(FEED, "0.05")
    await house.start({"plan": LIVE, **chosen("money")})
    await house.minutes(2)
    (below,) = told(phone, PUSH_NEGATIVE_PRICE)
    assert below["message"] == (
        f"Buying power costs -$0.05 per kWh until {until}. "
        "A good time to run big things."
    )
