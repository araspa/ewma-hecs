# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: ready-made buyback prices, and special prices in the seasonal comparison."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.seasons import seasonal_comparison
from custom_components.hecs.core.tariff import Tariff
from custom_components.hecs.plans import TEMPLATES
from custom_components.hecs.prices import build_tariff

HOUR = 3600


@pytest.mark.parametrize("key", ["synergy_ev", "synergy_midday", "synergy_a1"])
def test_lead_14_synergy_templates_pay_the_published_buyback(key: str) -> None:
    """A template with checked prices pays what the company publishes for sold solar.

    Synergy's public buyback page: 10 cents a unit from 3pm to 9pm, and 2 cents
    before 3pm or after 9pm, effective 1 July 2025.
    """
    tariff = build_tariff(TEMPLATES[key].options())

    def pays(hour: int, minute: int = 0) -> float:
        return tariff.export_price(datetime(2026, 12, 9, hour, minute))

    # Control: the evening price was right already, to the minute.
    assert [pays(15), pays(20, 59)] == [0.10, 0.10]
    assert [pays(0), pays(12), pays(14, 59), pays(21)] == [0.02] * 4


# 1 March 2024: 21 hours of 1 kWh at 0.30 are 6.30, and the day costs 1.00.
# From 11:00 to 14:00 the house buys 5 kWh and sells 1 kWh an hour. Selling pays
# 3 x 0.05 = 0.15. At 0.30 the 15 kWh cost 4.50: 6.30 + 1.00 + 4.50 - 0.15 = 11.65.
# In a free session they cost nothing: 6.30 + 1.00 - 0.15 = 7.15.
# With half of each hour free they cost 2.25: 6.30 + 1.00 + 2.25 - 0.15 = 9.40.
# The offer: 36 kWh x 0.25 + 1.00 = 10.00, and it pays nothing for sold power.
@pytest.mark.parametrize(
    ("price", "paid_an_hour", "live", "own_cost"),
    [
        (None, 1.50, False, 11.65),  # control: no special price
        (0.0, 0.0, True, 11.65),  # control: a live price of an earlier plan
        (0.0, 0.0, False, 7.15),
        (0.15, 0.75, False, 9.40),
    ],
    ids=["usual", "earlier_live_plan", "free", "half_free"],
)
def test_lead_54_a_special_price_counts_in_the_seasonal_comparison(
    price: float | None, paid_an_hour: float, live: bool, own_cost: float
) -> None:
    """In the hours of a special price, the own plan costs what was paid."""
    midnight = int(datetime(2024, 3, 1, tzinfo=UTC).timestamp())
    rows = {
        ts: HourRow(ts, seconds=HOUR, grid_in=1.0, cost=0.30)
        for ts in range(midnight, midnight + 24 * HOUR, HOUR)
    }
    session = [midnight + hour * HOUR for hour in (11, 12, 13)]
    for ts in session:
        rows[ts] = HourRow(
            ts,
            seconds=HOUR,
            grid_in=5.0,
            grid_out=1.0,
            cost=paid_an_hour,
            credit=0.05,
            price_in=price,
            price_out=None if price is None else 0.05,
        )
    own = Tariff("Own", 0.30, supply_per_day=1.0, export_rate=0.05)
    report = seasonal_comparison(
        rows,
        [own, Tariff("Offer", 0.25, supply_per_day=1.0)],
        datetime(2024, 3, 2, 15, tzinfo=UTC),
        own=own,
        kept_s=dict.fromkeys(session, float(HOUR)) if live else {},
    )
    for period in ("this_month", "last_90_days"):
        costs = {p["name"]: p["cost"] for p in report[period]["costs"]}
        assert costs["Offer"] == pytest.approx(10.0)
        assert costs["Own"] == pytest.approx(own_cost)
