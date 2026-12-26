# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A storm source that is silent after a long power cut. Every value is made up."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import CoreState, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util

from .common import CHARGING, FLAT, FRONIUS, House
from .test_audit_amber_c import modes
from .test_audit_cctl4_a_storm import storm_seen
from .test_audit_coord_life import start_again, stop
from .test_storm_watch import STORM, WARNINGS

HOUR = 3600
CALM = "weather.test_calm"

# ------------------------------------ lead-262: a storm over a long power cut


async def silent_and_off(hass: HomeAssistant, house: House, off_s: int) -> None:
    """The source falls silent, and then Home Assistant is off for some time."""
    hass.states.async_set(WARNINGS, "unavailable", {})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    await stop(house)
    house.freezer.tick(off_s)
    house.calls.clear()


@pytest.mark.parametrize("off_s", [2 * HOUR, pytest.param(HOUR // 2, id="control")])
@pytest.mark.parametrize("watch_only", [False, True])
async def test_lead_262_a_silent_storm_outlives_a_long_power_cut(
    hass: HomeAssistant, house: House, sky: Any, off_s: int, watch_only: bool
) -> None:
    """Two hours without power are well inside the 12 hours a silent source counts.

    The price is flat, so only the storm reserve of 80 % is a reason to charge.
    """
    sky.peak, house.soc = 0, 40
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.add_inverter()
    plan = {**FRONIUS, "plan": FLAT, "warning_entities": [WARNINGS]}
    await house.start({**plan, "watch_only": watch_only})
    if not watch_only:
        await house.control()
    await house.tick()
    await silent_and_off(hass, house, off_s)
    await start_again(house)
    await house.minutes(10)
    assert house.state("binary_sensor", "storm_watch") == "on"
    if watch_only:
        assert house.written() == []
    else:
        assert modes(house) == [CHARGING]


@pytest.mark.parametrize(("off_h", "shown"), [(10, "on"), (13, "off")])
async def test_lead_262_the_half_day_runs_from_the_last_word(
    hass: HomeAssistant, house: House, off_h: int, shown: str
) -> None:
    """The time without power counts: 12 hours after the last word it is over."""
    await storm_seen(hass, house)
    await silent_and_off(hass, house, off_h * HOUR)
    await start_again(house)
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == shown
    # 13 hours and 5 minutes after the word: the half day and the usual hour are over.
    await house.jump(dt_util.now() + timedelta(hours=max(13 - off_h, 0), minutes=5))
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_lead_262_a_storm_that_was_over_does_not_come_back(
    hass: HomeAssistant, house: House
) -> None:
    """The source said it is over before the power cut, so there is nothing to keep."""
    await storm_seen(hass, house)
    hass.states.async_set(WARNINGS, "0", {})
    await house.tick()
    await silent_and_off(hass, house, 2 * HOUR)
    await start_again(house)
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "off"


@pytest.mark.parametrize("source", ["warning", "forecast"])
async def test_lead_262_a_source_that_is_still_loading_is_not_silent(
    hass: HomeAssistant, house: House, source: str
) -> None:
    """While Home Assistant starts, a source may load after HECS, and then say no."""
    gusts = [120.0]

    async def forecast(call: ServiceCall) -> dict[str, Any]:
        when = (dt_util.utcnow() + timedelta(hours=2)).isoformat()
        return {CALM: {"forecast": [{"datetime": when, "wind_gust_speed": gusts[0]}]}}

    def loaded(word: str) -> None:
        if source == "warning":
            hass.states.async_set(WARNINGS, word, {"warnings": [{"title": STORM}]})
        else:
            hass.states.async_set(CALM, "sunny", {"wind_speed_unit": "km/h"})
            hass.services.async_register(
                "weather",
                "get_forecasts",
                forecast,
                supports_response=SupportsResponse.ONLY,
            )

    loaded("1")
    key = {"warning_entities": [WARNINGS]}
    await house.start(
        {"plan": FLAT, **(key if source == "warning" else {"gust_weather": CALM})}
    )
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    await stop(house)
    if source == "warning":
        hass.states.async_remove(WARNINGS)
    else:
        hass.services.async_remove("weather", "get_forecasts")
    house.freezer.tick(5 * HOUR)
    hass.set_state(CoreState.starting)
    await start_again(house)
    assert house.state("binary_sensor", "storm_watch") == "off"
    # The storm has passed, and that is the first thing the source says.
    gusts[0] = 10.0
    if source == "warning":
        hass.states.async_set(WARNINGS, "0", {})
    else:
        loaded("0")
    hass.set_state(CoreState.running)
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "off"
