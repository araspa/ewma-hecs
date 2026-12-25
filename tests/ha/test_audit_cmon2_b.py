# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A plan comparison that nobody waits for any more."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.core import savings

from .common import TOU, House
from .test_audit_cmoney_a import offer
from .test_prices import remember

DAYS = 5


# The best case is worked out day by day: 5 days for each plan. A stop during a day
# lets that day end. The 7th day is the second day of the second plan.
@pytest.mark.parametrize("stop_at", [0, 1, 7])
async def test_lead_108_a_stop_ends_the_plan_comparison(
    house: House, monkeypatch: pytest.MonkeyPatch, stop_at: int
) -> None:
    """When HECS stops, a comparison under way ends at once and shows no half answer."""
    await house.start({"plan": TOU}, [offer("Offer", 0.20), offer("Third", 0.25)])
    remember(house, DAYS, None)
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
    days, costs, best = await house.hass.async_add_executor_job(hub.compare, DAYS + 1)
    hub._closing = False
    assert days == DAYS
    # 120 hours of 1 kWh and 5 daily charges of 1.00.
    shown = dict(costs)
    assert shown["Offer"] == pytest.approx(29.0)
    assert shown["Third"] == pytest.approx(35.0)
    if stop_at:
        assert planned == stop_at
        assert best == {}
    else:  # control: nobody stops HECS
        assert planned == DAYS * len(costs)
        assert set(best) == set(shown)
        assert None not in best.values()
    assert house.written() == []
