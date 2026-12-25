# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The what-if answer."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.hecs.core import savings

from .common import TOU, House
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
