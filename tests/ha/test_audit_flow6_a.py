# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Skipping the page Your house keeps the forecast answer that stood on it."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import DOMAIN

from .common import GRID, SOLAR, House
from .conftest import Sky
from .test_config_flow import Walk, meters, start
from .test_learning import saved_day


async def to_house(hass: HomeAssistant) -> Walk:
    """The wizard of a home with a grid meter only, up to the page Your house."""
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("check")
    await walk.answer("plan", template="flat", price_unit="whole")
    return await walk.answer("plan_rates", base_rate=0.31)


@pytest.mark.parametrize("skip", [False, True], ids=["saved", "skipped"])
async def test_lead_244_a_forecast_switch_left_off_is_saved_as_no(
    hass: HomeAssistant, house: House, sky: Sky, skip: bool
) -> None:
    """The page says that the forecast choice still applies when it is skipped.

    Control: the same page with the same switch, saved instead of skipped.
    """
    house.report()
    walk = await to_house(hass)
    assert walk.offered()["open_meteo"] is False  # the owner sees the switch, off
    await walk.answer("house", skip=skip)
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done.get("open_meteo") is False
    # Watch only has no third state: a missing one is off, on both ways out.
    assert "watch_only" not in walk.done
    assert sky.asked == 0


async def test_lead_244_a_home_with_solar_keeps_its_answer_when_it_skips(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the switch on the page, a skip changes nothing about the forecast."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)
    meters(hass)
    walk = await start(hass, solar=True, battery=False)
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("solar", solar_power=[SOLAR])
    await walk.answer("check")
    await walk.answer("forecast", kwp=5)
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.31)
    assert "open_meteo" not in walk.offered()
    await walk.answer("house", skip=True)
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done["open_meteo"] is True  # as agreed on the forecast page


@pytest.mark.parametrize("skip", [False, True], ids=["saved", "skipped"])
async def test_lead_245_a_home_that_left_the_forecast_off_gets_ready_for_control(
    hass: HomeAssistant, house: House, sky: Sky, skip: bool
) -> None:
    """After 7 learned and 3 watched days a home with nothing wrong is ready.

    The home is set up by the wizard itself, then runs for real.
    """
    house.report()
    walk = await to_house(hass)
    await walk.answer("house", skip=skip)
    await walk.answer("alerts")
    await walk.answer("ai")
    await hass.async_block_till_done(wait_background_tasks=True)
    (house.entry,) = hass.config_entries.async_entries(DOMAIN)  # type: ignore[assignment]
    await house.minutes(2)
    hub = house.hub
    today = house.freezer().date()
    for back in range(8, 0, -1):
        day = today - timedelta(days=back)
        hub.learn_day(day, saved_day(day, load=0.5, grid_in=0.5))
    assert hub.load_model.days_learned >= 7
    assert hub.since is not None
    hub.since -= 3 * 86400
    await house.minutes(2)

    assert hub.data.problems == {}
    assert house.state("binary_sensor", "problem") == "off"
    assert house.state("sensor", "stage") == "ready"
    assert sky.asked == 0
    assert house.written() == []
