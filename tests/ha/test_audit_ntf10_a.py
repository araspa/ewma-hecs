# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sun that is held back is free to use, and a full day of use is a whole day."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs import assist

from .common import FLAT, House, at

# ------------------------------------------------ lead-228: sun that is held back

# The plan is flat: 0.30 to buy a kWh and 0.05 for a kWh sold. The battery is full
# and the sun makes far more than the house takes.


@pytest.mark.parametrize(
    ("limit", "sold", "price"),
    [
        # Control: no limit, so a kWh more use is a kWh less sold.
        pytest.param(None, True, 0.05, id="control-no-limit"),
        # Nothing may be sold, so a kWh more use takes sun that is thrown away.
        pytest.param(0.0, False, 0.0, id="limit-of-nothing"),
        # 1 kW is sold and the rest thrown away: more use still costs nothing.
        pytest.param(1.0, True, 0.0, id="limit-cuts-a-part"),
    ],
)
async def test_lead_228_sun_held_back_by_the_limit_is_free_to_use(
    house: House, limit: float | None, sold: bool, price: float
) -> None:
    """Sun that the selling limit throws away is priced at nothing, not as bought."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv, house.load = 100.0, 3.0, 0.5
    options: dict[str, Any] = {"plan": FLAT, "watch_only": True}
    if limit is not None:
        options["export_limit"] = limit
    await house.start(options)
    await house.minutes(12)
    slots = house.hub.data.plan.slots
    assert any(s.grid_out > 0.05 for s in slots) is sold
    assert any(s.lost > 0.05 for s in slots) is (limit is not None)
    found = assist.cheapest_hours(house.hub, 1.0)
    assert (found["price_then"], found["on_spare_sun"]) == (price, True)
