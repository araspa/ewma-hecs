# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Three follow-ups: the forecast message, stopped sales and a full day of use."""

from __future__ import annotations

from typing import Any

import pytest

from .common import BASE, House, at
from .conftest import Sky

NO_SOLAR: dict[str, Any] = {"has_solar": False, "solar_power": [], "arrays": []}
ASK = (
    "Nothing is sent until you say so, so there is no temperature forecast. "
    "Turn on Use the built-in forecast in Configure, under Your house, "
    "or fill in Weather there"
)


@pytest.mark.parametrize("home", [NO_SOLAR, {}], ids=["no_solar", "solar"])
async def test_lead_238_a_home_never_asked_is_told_so_and_keeps_being_told(
    house: House, sky: Sky, monkeypatch: pytest.MonkeyPatch, home: dict[str, Any]
) -> None:
    """Health says at once where to answer, and never calls that a late forecast."""
    monkeypatch.delitem(BASE, "open_meteo")  # a home never asked
    await house.start(home)
    assert house.hub.data.problems.get("forecast") == ASK
    for hour in range(2, 9):  # past the six hours of the late forecast message
        await house.jump(at(f"2026-06-10T{hour:02}:10"))
    assert house.hub.data.problems.get("forecast") == ASK
    assert sky.asked == 0
