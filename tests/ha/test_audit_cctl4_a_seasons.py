# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Which kept prices count as special in the comparison of whole days."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at
from .test_audit_cmoney_a import BARE, offer


@pytest.mark.parametrize(
    ("covered", "live_until", "own"),
    [
        # Kept by an older version, which did not say for how long the price was
        # known: 24 x 0.30 + 1.00 on the plan of now.
        pytest.param(False, None, 8.20, id="unknown-origin"),
        # The home had live prices until the 11th and then took a flat plan. The
        # 0.05 of the 9th was a live price, so the plan of now costs 8.20 again.
        pytest.param(True, "2026-06-11T00:30", 8.20, id="was-live"),
        # A real special price all day: 24 x 0.05 + 1.00 was paid.
        pytest.param(True, None, 2.20, id="control-special-price"),
    ],
)
async def test_lead_152_only_a_special_price_replaces_the_price_of_the_plan(
    house: House, covered: bool, live_until: str | None, own: float
) -> None:
    """A price of unknown origin, or of the live plan before, is no special price."""
    await house.start({**BARE, "plan": FLAT}, [offer("Offer", 0.25)])
    start = int(at("2026-06-09T00:00").timestamp())
    ledger = house.hub.ledger
    for ts in range(start, start + 24 * 3600, 3600):
        ledger.rows[ts] = HourRow(
            ts=ts,
            load=1.0,
            grid_in=1.0,
            cost=0.05,
            price_in=0.05,
            price_out=0.05,
            seconds=3600.0,
        )
        if covered:
            ledger.kept_s[ts] = 3600.0
    if live_until:
        house.hub.live_until = at(live_until).timestamp()
    await house.jump(at("2026-06-11T01:00"))
    shown = house.attributes("sensor", "cheapest_plan")["complete_periods"]
    period = shown["this_month"]
    assert period["days"] == 1
    costs = {plan["name"]: plan["cost"] for plan in period["costs"]}
    # By hand: 24 x 0.25 + 1.00.
    assert costs["Offer"] == pytest.approx(7.0)
    assert costs["Test plan"] == pytest.approx(own)
