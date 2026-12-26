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

from .common import BASE, FLAT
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


@pytest.mark.parametrize(
    ("cleared", "another", "left"),
    [
        (2, True, [1.0, 3.0]),  # the middle group goes, the third stays
        (3, True, [1.0, 2.0]),  # control: clearing the last group
        (2, False, [1.0]),  # control: "no more groups" was chosen
    ],
)
async def test_setup_02_clearing_a_group_removes_that_group_only(
    hass: HomeAssistant, place: str, cleared: int, another: bool, left: list[float]
) -> None:
    """Clearing the size of one group of panels keeps the groups after it."""
    entry = _made(hass, arrays=_groups(3))
    walk = await (await _forecast_page(hass, entry)).answer("forecast")
    for _ in range(3):
        if walk.result["type"] is not FlowResultType.FORM:
            break
        # A group moves up a place once the one before it is gone, so go by size.
        if walk.offered().get("kwp") == cleared:
            await walk.answer("panels", kwp=None, more_panels=another)
        else:
            await walk.answer("panels")
    assert [a["kwp"] for a in entry.options["arrays"]] == left
    names = [f"Panels {n}" for n in range(1, len(left) + 1)]
    assert [a["name"] for a in entry.options["arrays"]] == names


@pytest.mark.parametrize(
    ("another", "left"),
    [(True, [2.0, 3.0]), (False, [])],  # the second case is the control
)
async def test_setup_02_clearing_the_first_group_keeps_the_others(
    hass: HomeAssistant, place: str, another: bool, left: list[float]
) -> None:
    """With other forecasts in use, clearing the first group keeps the rest."""
    _forecasters(hass, {"east": ConfigEntryState.LOADED})
    entry = _made(hass, open_meteo=False, forecast_entries=["east"], arrays=_groups(3))
    walk = await _forecast_page(hass, entry)
    await walk.answer("forecast", kwp=None, more_panels=another)
    for _ in range(3):
        if walk.result["type"] is FlowResultType.FORM:
            await walk.answer("panels")
    assert [a["kwp"] for a in entry.options["arrays"]] == left


async def _rates(
    hass: HomeAssistant, plan: dict[str, Any], unit: str = "small"
) -> tuple[Walk, MockConfigEntry]:
    """The price page for a saved plan."""
    entry = _made(hass, plan={**plan, "price_unit": "small"})
    walk = await (await settings(hass, entry)).choose("init", "plan")
    return await walk.answer("plan", price_unit=unit), entry


BUYBACK = {
    "name": "Buyback",
    "rate": 0.0099,  # 0.99 cents
    "start": "17:00",
    "end": "20:00",
    "days": "all",
    "months": [],
    "direction": "export",
}
TINY_SELLING = {
    **FLAT,
    "plan_type": "tou",
    "export_rate": 0.0004,
    "windows": [BUYBACK],
}


async def test_setup_03_a_tiny_selling_price_hecs_filled_in_can_be_saved(
    hass: HomeAssistant, place: str
) -> None:
    """A price HECS put on the page itself is not refused when left alone."""
    walk, entry = await _rates(hass, TINY_SELLING)
    assert walk.offered()["export_rate"] == 0.04  # 0.0004 dollars is 0.04 cents
    # A typo is still caught, and the retry still knows what HECS first filled in.
    await walk.answer("plan_rates", export_rate=0.05)
    assert _errors(walk) == {"export_rate": "price_too_small"}
    await walk.answer("plan_rates", export_rate=0.04)
    assert _errors(walk) == {}
    await walk.answer("plan_window")
    assert _errors(walk) == {}
    saved = entry.options["plan"]
    assert saved["export_rate"] == 0.0004
    assert saved["windows"][0]["rate"] == 0.0099


async def test_setup_03_control_a_typed_tiny_price_is_still_questioned(
    hass: HomeAssistant, place: str
) -> None:
    """Dollars typed into the cents box are still caught."""
    selling = {**BUYBACK, "rate": 0.10}
    walk, _ = await _rates(
        hass, {**TINY_SELLING, "export_rate": 0.05, "windows": [selling]}
    )
    await walk.answer("plan_rates", export_rate=0.05)  # meant as 5 cents
    assert _errors(walk) == {"export_rate": "price_too_small"}
    await walk.answer("plan_rates", export_rate=5)
    await walk.answer("plan_window", rate=0.10)  # meant as 10 cents
    assert _errors(walk) == {"rate": "price_too_small"}


@pytest.mark.parametrize(
    ("unit", "typed", "problem"),
    [
        ("small", {"supply": 1.10}, {"supply": "price_too_small"}),  # dollars as c
        ("whole", {"supply": 110}, {"supply": "price_too_big"}),  # cents as dollars
        ("small", {"demand_rate": 0.30}, {"demand_rate": "price_too_small"}),
        ("whole", {"demand_rate": 30}, {"demand_rate": "price_too_big"}),
    ],
)
async def test_setup_04_daily_and_demand_charges_are_unit_checked(
    hass: HomeAssistant,
    place: str,
    unit: str,
    typed: dict[str, float],
    problem: dict[str, str],
) -> None:
    """A daily or demand charge a hundred times too big or small is questioned."""
    walk, _ = await _rates(hass, FLAT, unit)
    await walk.answer("plan_rates", **typed)
    assert _errors(walk) == problem


@pytest.mark.parametrize(
    ("unit", "typed", "stored"),
    [
        ("small", {"supply": 110, "demand_rate": 30}, (1.10, 0.30)),
        ("whole", {"supply": 1.10, "demand_rate": 0.30}, (1.10, 0.30)),
        ("small", {"supply": 0, "demand_rate": 8}, (0.0, 0.08)),
    ],
)
async def test_setup_04_control_real_charges_are_saved(
    hass: HomeAssistant,
    place: str,
    unit: str,
    typed: dict[str, float],
    stored: tuple[float, float],
) -> None:
    """Ordinary daily and demand charges pass in either unit."""
    walk, entry = await _rates(hass, FLAT, unit)
    await walk.answer("plan_rates", **typed)
    assert _errors(walk) == {}
    saved = entry.options["plan"]
    assert (saved["supply"], saved["demand_rate"]) == stored


async def test_setup_04_control_a_saved_charge_left_alone_is_kept(
    hass: HomeAssistant, place: str
) -> None:
    """Saving an unchanged page is never refused for the charges already saved."""
    walk, entry = await _rates(hass, {**FLAT, "supply": 0.011})
    await walk.answer("plan_rates")
    assert _errors(walk) == {}
    assert entry.options["plan"]["supply"] == 0.011


LIVE = {
    "plan_type": "live",
    "plan_name": "Live plan",
    "live_import": "sensor.test_price",
    "base_rate": 0.30,
    "windows": [],
}


@pytest.mark.parametrize(
    ("unit", "typed", "problem"),
    [
        ("small", {"export_rate": 0.05}, {"export_rate": "price_too_small"}),
        ("small", {"supply": 1.10}, {"supply": "price_too_small"}),
        ("whole", {"live_extra": 31}, {"live_extra": "price_too_big"}),
    ],
)
async def test_setup_04_live_plan_prices_are_unit_checked(
    hass: HomeAssistant,
    place: str,
    unit: str,
    typed: dict[str, float],
    problem: dict[str, str],
) -> None:
    """The fixed amounts of a plan with live prices get the same unit check."""
    walk, _ = await _rates(hass, LIVE, unit)
    await walk.answer("plan_live", **typed)
    assert _errors(walk) == problem


async def test_setup_04_control_a_small_extra_per_kwh_is_saved(
    hass: HomeAssistant, place: str
) -> None:
    """A fee of half a cent for each kWh is a real price."""
    walk, entry = await _rates(hass, LIVE)
    await walk.answer("plan_live", live_extra=0.5)
    assert _errors(walk) == {}
    assert entry.options["plan"]["live_extra"] == 0.005
