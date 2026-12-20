# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The storm watch: warnings and the wind forecast keep the storm reserve."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.storm import storm_in

from .common import CHARGING, FLAT, FRONIUS, NORMAL, House

EN = Path(__file__).parents[2] / "custom_components" / "hecs" / "translations"
WARNINGS = "sensor.test_warnings"
WEATHER = "weather.test_home"
STORM = "Severe Thunderstorm Warning for the Perth area"


class Forecast:
    """A pretend weather service with one strong gust ahead."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Answer weather.get_forecasts."""
        self.asked = 0
        self.gust: float | None = 110.0
        self.broken = False
        hass.states.async_set(WEATHER, "cloudy", {"wind_speed_unit": "km/h"})
        hass.services.async_register(
            "weather",
            "get_forecasts",
            self._answer,
            supports_response=SupportsResponse.ONLY,
        )

    async def _answer(self, call: ServiceCall) -> ServiceResponse:
        self.asked += 1
        if self.broken:
            raise HomeAssistantError("The weather service is away")
        soon = dt_util.now().replace(minute=0, second=0, microsecond=0)
        return {
            WEATHER: {
                "forecast": [
                    {
                        "datetime": (soon + timedelta(hours=h)).isoformat(),
                        "wind_gust_speed": self.gust if h == 3 else 20.0,
                        "condition": "cloudy",
                    }
                    for h in range(24)
                ]
            }
        }


def test_the_words_promise_only_what_the_watch_finds() -> None:
    # The watch does not act on flood or fire warnings, so the text never says so.
    assert storm_in(["Flood Warning for the Swan River"]) is None
    assert storm_in(["Bushfire Emergency Warning"]) is None
    strings = json.loads((EN / "en.json").read_text(encoding="utf-8"))
    for flow in ("config", "options"):
        steps = strings[flow]["step"].values()
        texts = [
            step["data_description"][key]
            for step in steps
            for key in ("warning_entities", "gust_weather")
            if key in step.get("data_description", {})
        ]
        assert len(texts) == 2, flow
        for text in texts:
            assert "flood" not in text.lower()
            assert "fire" not in text.lower()


async def test_a_warning_fills_the_battery_and_says_why(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "warning_entities": [WARNINGS]})
    await house.control()
    assert house.state("number", "storm_reserve") == "80.0"
    await house.minutes(12)
    assert house.state("binary_sensor", "storm_watch") == "on"
    attrs = house.attributes("binary_sensor", "storm_watch")
    assert attrs["source"] == "warning"
    assert attrs["reason"] == STORM
    assert house.mode == CHARGING
    assert f"Storm reserve: {STORM}" in house.state("sensor", "why")
    # The warning ends. The reserve waits an hour, in case of another band.
    hass.states.async_set(WARNINGS, "0", {})
    await house.minutes(30)
    assert house.state("binary_sensor", "storm_watch") == "on"
    await house.minutes(40)
    assert house.state("binary_sensor", "storm_watch") == "off"
    assert house.attributes("binary_sensor", "storm_watch")["source"] is None


async def test_a_strong_gust_ahead_counts(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    forecast = Forecast(hass)
    sky.peak = 100
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "gust_weather": WEATHER})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    attrs = house.attributes("binary_sensor", "storm_watch")
    assert attrs["source"] == "forecast"
    assert attrs["reason"].startswith("Gusts of 110 km/h are forecast for Wednesday")
    await house.minutes(60)
    # Asked at most every half hour.
    assert 2 <= forecast.asked <= 3
    # Control is off: the watch changes the advice only.
    assert house.sent() == []


async def test_a_broken_forecast_is_no_storm(hass: HomeAssistant, house: House) -> None:
    forecast = Forecast(hass)
    forecast.broken = True
    await house.start({"plan": FLAT, "gust_weather": WEATHER})
    await house.minutes(5)
    assert forecast.asked == 1
    assert house.state("binary_sensor", "storm_watch") == "off"
    assert house.hub.last_update_success


async def test_watch_only_sends_nothing_in_a_storm(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "plan": FLAT, "warning_entities": [WARNINGS], "watch_only": True}
    )
    await house.minutes(20)
    assert house.state("binary_sensor", "storm_watch") == "on"
    assert house.mode == NORMAL
    assert house.sent() == []


async def test_the_watch_survives_a_restart(hass: HomeAssistant, house: House) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    hass.states.async_set(WARNINGS, "0", {})
    assert house.entry is not None
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    assert house.attributes("binary_sensor", "storm_watch")["reason"] == STORM


async def test_a_marine_warning_is_no_storm(hass: HomeAssistant, house: House) -> None:
    hass.states.async_set(
        WARNINGS, "1", {"warnings": [{"title": "Gale Warning for Perth Local Waters"}]}
    )
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "off"
