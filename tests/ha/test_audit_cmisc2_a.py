# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Forecasts that were fetched while the clock was ahead."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import providers

YEAR = 365 * 86400
T = 1_800_000_000.0

# ---------------------------------------- lead-165: the clock was a year ahead


def fetched(hass: HomeAssistant, ahead: float) -> providers.Forecasts:
    """A house whose last forecast was saved with a clock this far ahead."""
    options: dict[str, Any] = {}
    before = providers.Forecasts(hass, options)
    before.weather = {int(T): (20.0, 0.5)}
    before.fetched_at = before.good_at = T + ahead
    forecasts = providers.Forecasts(hass, options)
    forecasts.load(before.dump())
    return forecasts


async def test_lead_165_forecasts_fetched_while_the_clock_was_ahead(
    hass: HomeAssistant,
) -> None:
    """A forecast from a time to come is asked for again now, not in a year."""
    forecasts = fetched(hass, YEAR)
    assert forecasts.due(T)
    assert forecasts.good_at == T
    # Control: a forecast of a minute ago is fresh.
    assert not fetched(hass, -60).due(T)


async def test_lead_165_a_block_set_while_the_clock_was_ahead(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked too often means a wait of 3 hours, not of a year."""
    forecasts = providers.Forecasts(hass, {})
    asked: list[float] = []

    async def too_often() -> None:
        asked.append(1)
        raise providers.ForecastError("Open-Meteo answered 429")

    monkeypatch.setattr(forecasts, "_refresh_open_meteo", too_often)
    await forecasts.async_refresh(T + YEAR)
    await forecasts.async_refresh(T + YEAR + 3 * 3600 - 1)
    assert len(asked) == 1  # control: inside the 3 hours nobody is asked
    await forecasts.async_refresh(T)
    assert len(asked) == 2
    await forecasts.async_refresh(T + 3 * 3600 - 1)
    assert len(asked) == 2
    await forecasts.async_refresh(T + 3 * 3600)
    assert len(asked) == 3
