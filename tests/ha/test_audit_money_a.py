# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Live prices in small coins, and prices that are not numbers."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import House, at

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


@pytest.mark.parametrize(
    ("unit", "price"),
    [
        # 25 cents, sentti, groszy or pence are a quarter of the whole coin.
        ("c€/kWh", 0.25),
        ("€c/kWh", 0.25),
        ("€ct/kWh", 0.25),
        ("eurocent/kWh", 0.25),
        ("snt/kWh", 0.25),
        ("grosz/kWh", 0.25),
        ("GBp/kWh", 0.25),
        ("ct/kWh", 0.25),
        # 25 pounds, euros or zloty stay 25.
        ("GBP/kWh", 25.0),
        ("€/kWh", 25.0),
        ("zł/kWh", 25.0),
    ],
)
async def test_money_19_small_coins_are_not_read_as_whole_ones(
    hass: HomeAssistant, house: House, unit: str, price: float
) -> None:
    """A price in cents is a hundredth, however the integration writes cents."""
    hass.states.async_set(PRICE, "25", {"unit_of_measurement": unit})
    await house.start({"plan": LIVE})
    assert float(house.state("sensor", "price")) == pytest.approx(price)


@pytest.mark.parametrize("word", ["nan", "inf", float("nan"), "unknown"])
async def test_money_19_a_price_that_is_no_number_is_no_price(
    hass: HomeAssistant, house: House, word: str | float
) -> None:
    """An hour listed without a real number is left out, never priced."""
    # It is just past 01:00.
    listed = [
        {
            "start": at(f"2026-06-10T{hour:02d}:00").isoformat(),
            "end": at(f"2026-06-10T{hour + 1:02d}:00").isoformat(),
            "price": price,
        }
        for hour, price in ((1, 0.11), (2, word), (3, 0.13))
    ]
    hass.states.async_set(PRICE, "0.11", {"prices": listed})
    await house.start({"plan": LIVE})
    table = house.hub.tariff.dynamic_import
    assert [round(price, 4) for _, _, price in table] == [0.11, 0.13]
