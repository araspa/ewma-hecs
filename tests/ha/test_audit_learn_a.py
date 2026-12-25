# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of what HECS learned, in Home Assistant: a damaged record, a finished day."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.shadow import ShadowDay

from .common import House


@pytest.mark.parametrize("damage", [{}, {"skills": [1]}, {"shade": 5}])
async def test_gaplearn_04_a_damaged_solar_record_does_not_stop_the_start(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    damage: dict[str, Any],
) -> None:
    """HECS starts with a damaged solar record and keeps the rest of what it saved."""
    entry = await house.start()
    assert await hass.config_entries.async_unload(entry.entry_id)
    data = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    data["solar"] = {**data["solar"], "day_error": {"value": 0.3, "n": 9}, **damage}
    data["shadow"] = {
        "comparison_version": 2,
        "days": [["2026-06-01", 2.0, 1.5, 24]],
    }
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert house.hub.solar.day_error.value == 0.3
    assert house.hub.shadow.days == [ShadowDay("2026-06-01", 2.0, 1.5, 24)]
