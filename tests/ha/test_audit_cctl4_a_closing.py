# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""No new comparison starts when HECS stops during the one before it."""

from __future__ import annotations

from typing import Any

import pytest

from .common import FLAT, House, at
from .test_audit_cmoney_a import BARE, offer


@pytest.mark.parametrize("stops", [True, False])
async def test_lead_108_no_whole_day_comparison_starts_after_a_stop(
    house: House, monkeypatch: pytest.MonkeyPatch, stops: bool
) -> None:
    """HECS stops while the plans are compared: the comparison of days stays away.

    The control is the same update without a stop: one comparison of days.
    """
    await house.start({**BARE, "plan": FLAT}, [offer("Offer", 0.25)])
    hub = house.hub
    compare, seasonal = hub.compare, hub._seasonal
    compared = 0
    asked = 0

    def stopped_during(*args: Any) -> Any:
        nonlocal compared
        compared += 1
        if stops:
            hub._closing = True  # as async_close does before anything else
        return compare(*args)

    def spy(*args: Any) -> Any:
        nonlocal asked
        asked += 1
        return seasonal(*args)

    monkeypatch.setattr(hub, "compare", stopped_during)
    monkeypatch.setattr(hub, "_seasonal", spy)
    house.freezer.move_to(at("2026-06-11T01:00"))
    house.report()
    # Moving the clock also makes the scheduled refresh due. A direct _tick
    # can return while that other refresh still owns the tariff comparison.
    # Use the coordinator to cancel the timer and await a single update.
    await hub.async_refresh()
    hub._closing = False
    assert hub.last_update_success
    assert compared == 1
    assert asked == (0 if stops else 1)
    assert house.written() == []
