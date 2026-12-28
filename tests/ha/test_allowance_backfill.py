# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A daily limit on a price period, in the history read at the first start."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import GRID, House, at
from .test_allowance import FREE
from .test_backfill import add_statistics
from .test_known_after_restart import NO_BATTERY


@pytest.fixture(autouse=True)
def _our_integration(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder has to come before everything else."""


async def test_a_past_day_uses_only_the_limit_for_free(
    hass: HomeAssistant, house: House
) -> None:
    """72 kWh in a day, 2 of them free, so 70 kWh at 0.30."""
    monday = int(at("2026-06-08T00:00").timestamp())
    use = dict.fromkeys(range(monday, monday + 86400, 3600), 3000.0)
    await add_statistics(hass, GRID, "W", use)
    await house.start(
        {**NO_BATTERY, "has_solar": False, "solar_power": [], "plan": FREE}
    )
    rows = house.hub.ledger.rows
    paid = sum(rows[ts].cost for ts in range(monday, monday + 86400, 3600))
    assert paid == pytest.approx(21.0, abs=0.01)
