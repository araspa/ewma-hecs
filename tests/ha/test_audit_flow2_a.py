# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Settings pages must keep what the owner chose and catch prices in the wrong unit."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from custom_components.hecs.const import DOMAIN

from .common import BASE
from .test_config_flow import Walk, settings

ROOF = {"tilt": 20.0, "azimuth": 0.0}


def _made(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    """HECS, already set up but not running."""
    entry = MockConfigEntry(domain=DOMAIN, title="HECS", options={**BASE, **options})
    entry.add_to_hass(hass)
    return entry


def _errors(walk: Walk) -> dict[str, str]:
    """What the page says is wrong. A finished flow has nothing to say."""
    return dict(walk.result.get("errors") or {})


def _groups(count: int) -> list[dict[str, Any]]:
    """Groups of panels of 1, 2, 3... kWp."""
    return [
        {"name": f"Panels {n}", "kwp": float(n), **ROOF} for n in range(1, count + 1)
    ]


def _forecasters(hass: HomeAssistant, states: dict[str, ConfigEntryState]) -> None:
    """A forecast integration with one config entry in each of the given states."""
    hass.config.components.add("energy")
    mock_integration(hass, MockModule("test_solar"))
    mock_platform(hass, "test_solar.energy", Mock(async_get_solar_forecast=Mock()))
    hass.config.components.add("test_solar")
    for name, state in states.items():
        MockConfigEntry(
            domain="test_solar", entry_id=name, title=name, state=state
        ).add_to_hass(hass)


async def _forecast_page(hass: HomeAssistant, entry: MockConfigEntry) -> Walk:
    """The forecast page of the settings."""
    return await (await settings(hass, entry)).choose("init", "forecast")


@pytest.mark.parametrize("open_meteo", [True, False])
async def test_setup_01_unloaded_forecast_stays_chosen(
    hass: HomeAssistant, place: str, open_meteo: bool
) -> None:
    """Saving a page unchanged keeps a chosen forecast that is only retrying."""
    retry = ConfigEntryState.SETUP_RETRY
    _forecasters(hass, {"east": retry, "west": retry, "spare": retry})
    # An integration that was uninstalled, but left its entry behind.
    MockConfigEntry(domain="gone_solar", entry_id="old", title="old").add_to_hass(hass)
    entry = _made(
        hass,
        open_meteo=open_meteo,
        arrays=_groups(1),
        forecast_entries=["east", "west", "old", "deleted"],
    )
    walk = await (await _forecast_page(hass, entry)).answer("forecast")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY, _errors(walk)
    # "deleted" has no config entry any more, so there is nothing to keep. "spare"
    # was never chosen, so it must not be added.
    assert sorted(entry.options["forecast_entries"]) == ["east", "old", "west"]


async def test_setup_01_control_loaded_forecast_stays_chosen(
    hass: HomeAssistant, place: str
) -> None:
    """The same page with a loaded forecast keeps it."""
    _forecasters(hass, {"east": ConfigEntryState.LOADED})
    entry = _made(
        hass, open_meteo=False, forecast_entries=["east"], arrays=[], inverter="none"
    )
    await (await _forecast_page(hass, entry)).answer("forecast")
    assert entry.options["forecast_entries"] == ["east"]
