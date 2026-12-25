# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Times the guard noted while the clock of the house was a year ahead."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN

from .common import FLAT, House
from .test_audit_coord_life import start_again, stop
from .test_storm_watch import STORM, WARNINGS, WEATHER, Forecast
from .test_trial import control, press, ready

YEAR = 365 * 86400


def saved_guard(house: House, storage: dict[str, Any]) -> dict[str, Any]:
    """What the guard has on disk."""
    assert house.entry
    found = storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]["guard"]
    assert isinstance(found, dict)
    return found


@pytest.mark.parametrize("ahead", [YEAR, 0], ids=["ahead", "control"])
async def test_lead_165_a_trial_from_a_clock_ahead_ends_after_a_day(
    house: House, hass_storage: dict[str, Any], ahead: int
) -> None:
    """A trial lasts 24 hours at most, counted from when the clock is right again."""
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    await press(house, "try_control")
    assert control(house) == "on"
    await stop(house)
    saved_guard(house, hass_storage)["trial"]["until"] += ahead
    await start_again(house)
    back = dt_util.now()
    assert control(house) == "on"
    await house.jump(back + timedelta(hours=23, minutes=30))
    assert control(house) == "on"
    await house.jump(back + timedelta(hours=24, minutes=1))
    assert control(house) == "off"
    assert house.state("sensor", "trial_ends") == "unknown"


@pytest.mark.parametrize("ahead", [YEAR, 0], ids=["ahead", "control"])
async def test_lead_165_a_storm_from_a_clock_ahead_ends_when_its_source_is_away(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], ahead: int
) -> None:
    """The last word of a source that is away counts for 12 hours, not for a year."""
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"
    await stop(house)
    storm = saved_guard(house, hass_storage)["storm"]
    storm["found_at"] += ahead
    storm["signs"] = {WARNINGS: [storm["found_at"], STORM]}
    hass.states.async_set(WARNINGS, "unavailable")
    await start_again(house)
    back = dt_util.now()
    await house.jump(back + timedelta(hours=11))
    assert house.state("binary_sensor", "storm_watch") == "on"
    # 12 hours after the last word, and the hour in which a storm may come back.
    await house.jump(back + timedelta(hours=12, minutes=1))
    await house.jump(back + timedelta(hours=13, minutes=5))
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_lead_165_the_wind_forecast_is_read_when_the_clock_is_right_again(
    hass: HomeAssistant, house: House
) -> None:
    """A forecast that is due in a year is asked for now."""
    forecast = Forecast(hass)
    await house.start({"plan": FLAT, "gust_weather": WEATHER})
    now = dt_util.utcnow().timestamp()
    guard = house.hub.guard
    await guard.async_storm(now + YEAR)
    asked = forecast.asked
    await guard.async_storm(now + YEAR + 60)
    assert forecast.asked == asked  # control: it is asked at most every half hour
    await guard.async_storm(now)
    assert forecast.asked == asked + 1
    await guard.async_storm(now + 60)
    assert forecast.asked == asked + 1
