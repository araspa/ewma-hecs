# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The what-if answer."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.hecs.core import savings

from .common import FLAT, TOU, House, at
from .test_audit_cmoney_a import BARE, measured
from .test_prices import remember

# ------------------------------------------------- the what-if answer and a stop


# The best case is worked out day by day, 8 days here. A stop during a day lets that
# day end.
@pytest.mark.parametrize("stop_at", [0, 1, 3])
async def test_lead_108_a_stop_ends_the_what_if_answer(
    house: House, monkeypatch: pytest.MonkeyPatch, stop_at: int
) -> None:
    """When HECS stops, a long what-if question ends too and says why."""
    await house.start({"plan": TOU})
    remember(house, 8, None)
    hub = house.hub
    plan_day = savings.plan_battery
    planned = 0

    def spy(*args: Any, **kwargs: Any) -> Any:
        nonlocal planned
        planned += 1
        if planned == stop_at:
            hub._closing = True  # as async_close does before anything else
        return plan_day(*args, **kwargs)

    monkeypatch.setattr(savings, "plan_battery", spy)
    if stop_at:
        with pytest.raises(ServiceValidationError, match="HECS is stopping"):
            await house.call("hecs.what_if", days=9)
        assert planned == stop_at
    else:  # control: nobody stops HECS
        answer = await house.call("hecs.what_if", days=9)
        assert answer
        assert answer["days"] == 8.0
        assert planned == 8
    hub._closing = False
    assert house.written() == []


# 3 to 9 June are 168 hours of 1 kW, bought at 0.05. The plan of now says 0.30.
@pytest.mark.parametrize(
    ("live_until", "cost"),
    [
        # All of them came before the fixed plan: 168 x 0.30.
        pytest.param("2026-06-10T00:00", 50.40, id="live-all-week"),
        # 72 hours came before it, 96 are special prices: 72 x 0.30 + 96 x 0.05.
        pytest.param("2026-06-06T00:00", 26.40, id="live-for-three-days"),
        # The house never had a live plan: 168 x 0.05.
        pytest.param(None, 8.40, id="control-never-live"),
    ],
)
async def test_lead_55_what_if_takes_no_old_live_price_for_a_special_one(
    house: House, live_until: str | None, cost: float
) -> None:
    """Hours of a former live plan are replayed at the price of the plan of now."""
    await house.start({**BARE, "plan": FLAT})
    # Kept as they are when the selling price was not known: not marked as live.
    measured(house, at("2026-06-03T00:00"), 168, 0.05, kept=True)
    if live_until:
        house.hub.live_until = at(live_until).timestamp()
    answer = await house.call("hecs.what_if", days=8)
    assert answer
    assert answer["self_use_cost"] == pytest.approx(cost)
