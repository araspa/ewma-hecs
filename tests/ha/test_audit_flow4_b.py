# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The home's place is not sent to the weather service before the owner agreed."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import providers
from custom_components.hecs.config_flow import _steps_for
from custom_components.hecs.const import DOMAIN

from .common import BASE, House
from .conftest import Sky
from .test_config_flow import meters, settings, start

NO_SOLAR: dict[str, Any] = {"has_solar": False, "solar_power": [], "arrays": []}


async def test_lead_216_no_location_is_sent_unless_the_owner_was_asked(
    hass: HomeAssistant, place: str, sky: Sky
) -> None:
    """Either a page offers the switch, or no request leaves the house."""
    options = {"has_solar": False, "has_battery": True}
    asked = "forecast" in _steps_for(options, first=True)
    forecasts = providers.Forecasts(hass, options)
    await forecasts.async_refresh(1000.0)
    assert asked or sky.asked == 0


@pytest.mark.parametrize(("answer", "requests"), [(None, 0), (True, 1), (False, 0)])
async def test_lead_216_nothing_is_sent_before_the_owner_agreed(
    house: House,
    sky: Sky,
    monkeypatch: pytest.MonkeyPatch,
    answer: bool | None,
    requests: int,
) -> None:
    """A home that was never asked about the built-in forecast sends nothing."""
    monkeypatch.delitem(BASE, "open_meteo")  # None below: a home never asked
    given = {} if answer is None else {"open_meteo": answer}
    await house.start(NO_SOLAR | given)
    assert sky.asked == requests
    told = house.hub.data.problems.get("forecast", "")
    # Only the home never asked is told what is missing and where to answer.
    assert ("no built-in forecast of the sun or the temperature" in told) is (
        answer is None
    )
    assert ("Use the built-in forecast" in told) is (answer is None)


async def test_lead_216_a_weather_entity_stands_in_for_a_home_never_asked(
    hass: HomeAssistant, place: str, sky: Sky
) -> None:
    """A home with a weather entity gets its weather there and is not nagged."""
    options = {"has_solar": False, "weather": "weather.test"}
    forecasts = providers.Forecasts(hass, options)
    await forecasts.async_refresh(1000.0)
    # The pretend entity does not exist, so only it may complain.
    assert (sky.asked, list(forecasts.problems)) == (0, ["weather"])


async def test_lead_216_a_home_without_solar_is_asked_and_can_say_no(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A home without solar has a page with the switch, off until turned on."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[BASE["grid_power"][0]])
    await walk.answer("check")
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.31)
    assert walk.offered()["open_meteo"] is False
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done["open_meteo"] is False

    # In the settings the same page turns it on, and off again.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    for wanted in (True, False):
        menu = await settings(hass, entry)
        await menu.choose("init", "house")
        await menu.answer("house", open_meteo=wanted)
        assert entry.options["open_meteo"] is wanted


async def test_lead_216_a_home_with_solar_is_asked_on_its_own_page_only(
    hass: HomeAssistant, place: str
) -> None:
    """A home with solar keeps its answer, and is not asked a second time."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**BASE, "open_meteo": False}
    )
    entry.add_to_hass(hass)
    menu = await settings(hass, entry)
    await menu.choose("init", "house")
    assert "open_meteo" not in menu.offered()
    await menu.answer("house")
    assert entry.options["open_meteo"] is False


@pytest.mark.parametrize(("turned_on", "saved"), [(True, True), (False, False)])
async def test_lead_216_skipping_the_house_page_keeps_a_yes(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    turned_on: bool,
    saved: bool,
) -> None:
    """Skip keeps the forecast switch as it stood, and never makes up a yes."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[BASE["grid_power"][0]])
    await walk.answer("check")
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.31)
    await walk.answer("house", open_meteo=turned_on, skip=True)
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done.get("open_meteo") is saved
