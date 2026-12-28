# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A forecast of the sun that stays away while the weather still comes in."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse

from custom_components.hecs.const import DOMAIN

from .common import House, at, hours
from .test_forecasts import flat_day, forecaster

# ------------------------ haeo-core-m4: other weather is not a new forecast of the sun

LATE = "No new forecast for over 6 hours"
WEATHER = {"weather": "weather.test"}


@pytest.fixture
def weather(hass: HomeAssistant) -> None:
    """A weather entity that always answers, with a mild and clear day."""

    async def forecasts(_call: ServiceCall) -> dict[str, Any]:
        start = at("2026-06-10T01:00")
        rows = [
            {
                "datetime": (start + hours(i)).isoformat(),
                "temperature": 20.0,
                "cloud_coverage": 0,
            }
            for i in range(48)
        ]
        return {"weather.test": {"forecast": rows}}

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )


async def until(house: House, first: int, last: int) -> str:
    """Ten past every hour, from the first to the last. Returns what health says."""
    for hour in range(first, last + 1):
        await house.jump(at(f"2026-06-10T{hour:02}:10"))
    return house.state("sensor", "health")


@pytest.mark.usefixtures("weather")
async def test_haeo_core_m4_weather_does_not_hide_a_missing_sun_forecast(
    house: House, sky: Any
) -> None:
    """The owner is told after six hours without the sun, also when weather comes in.

    The last sun forecast came at 01:00, so 06:10 is early and 08:10 is late.
    """
    await house.start(WEATHER)
    sky.status = 503
    assert LATE not in await until(house, 2, 6)
    text = await until(house, 7, 8)
    assert set(house.hub.forecasts.problems) == {"open_meteo"}  # the weather came
    assert f"{LATE} (open_meteo: Open-Meteo answered 503)" in text
    assert house.state("binary_sensor", "problem") == "on"
    assert house.written() == []


@pytest.mark.usefixtures("weather")
@pytest.mark.parametrize(
    "options",
    [
        pytest.param({"open_meteo": False, **WEATHER}, id="weather-entity"),
        pytest.param({"arrays": []}, id="open-meteo-for-weather-only"),
    ],
)
async def test_haeo_core_m4_weather_does_not_hide_a_forecaster_that_is_down(
    hass: HomeAssistant, house: House, options: dict[str, Any]
) -> None:
    """The only forecaster of the sun is missed, whoever still sends the weather."""
    answer: Any = flat_day(1000)
    names = forecaster(hass, "test_solar", {"roof": lambda: answer})
    await house.start({"forecast_entries": names, **options})
    answer = None
    text = await until(house, 2, 8)
    assert f"{LATE} (solar_forecasts: No forecast from roof)" in text


async def test_haeo_core_m4_one_forecaster_that_answers_is_enough(
    hass: HomeAssistant, house: House
) -> None:
    """Two forecasters of the whole roof: while one answers, the sun is known."""
    good = forecaster(hass, "test_solar", {"good": flat_day(1000)})
    bad = forecaster(hass, "other_solar", {"bad": None})
    await house.start({"open_meteo": False, "forecast_entries": [*good, *bad]})
    text = await until(house, 2, 8)
    assert set(house.hub.forecasts.problems) == {"solar_forecasts"}
    assert LATE not in text


async def test_haeo_core_m4_control_half_a_roof_is_not_enough(
    hass: HomeAssistant, house: House
) -> None:
    """Two roofs of one forecaster add up, so without one of them the sun is not known."""
    west: Any = flat_day(500)
    names = forecaster(
        hass, "test_solar", {"east": flat_day(1000), "west": lambda: west}
    )
    await house.start({"open_meteo": False, "forecast_entries": names})
    west = None
    assert LATE in await until(house, 2, 8)


async def test_haeo_core_m4_control_a_removed_forecast_is_still_told(
    hass: HomeAssistant, house: House
) -> None:
    """Nobody knows which roof a removed forecast was for, so the owner is told."""
    names = forecaster(hass, "test_solar", {"roof": flat_day(1000)})
    await house.start({"open_meteo": False, "forecast_entries": [*names, "gone"]})
    assert "a removed forecast" in await until(house, 2, 8)


@pytest.mark.usefixtures("weather")
async def test_haeo_core_m4_control_another_forecaster_answers_all_night(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """In the dark hours too, one sun forecast that comes in is enough."""
    names = forecaster(hass, "test_solar", {"roof": flat_day(1000)})
    await house.start({"forecast_entries": names, **WEATHER})
    sky.status = 503
    assert LATE not in await until(house, 2, 8)


@pytest.mark.usefixtures("weather")
@pytest.mark.parametrize(
    "roof",
    [pytest.param({"arrays": []}, id="no-roof"), pytest.param({}, id="old-roof")],
)
async def test_haeo_core_m4_control_a_home_without_panels_misses_nothing(
    house: House, sky: Any, roof: dict[str, Any]
) -> None:
    """Without panels the weather is all there is to wait for, and it comes in."""
    await house.start({"has_solar": False, "solar_power": [], **roof, **WEATHER})
    sky.status = 503
    assert LATE not in await until(house, 2, 8)
    assert house.state("binary_sensor", "problem") == "off"


@pytest.mark.usefixtures("weather")
@pytest.mark.parametrize(
    "options", [pytest.param(WEATHER, id="weather"), pytest.param({}, id="no-weather")]
)
async def test_haeo_core_m4_a_new_home_has_not_waited_six_hours_yet(
    house: House, sky: Any, options: dict[str, Any]
) -> None:
    """The first question was at 01:00, so at 06:10 it is not six hours yet."""
    sky.status = 503
    await house.start(options)
    assert LATE not in await until(house, 2, 6)
    assert LATE in await until(house, 7, 8)


@pytest.mark.usefixtures("weather")
async def test_haeo_core_m4_an_upgrade_counts_from_the_saved_time(
    house: House, sky: Any, hass_storage: dict[str, Any]
) -> None:
    """After an upgrade the six hours start at the time the old version had saved.

    The old version had noted 02:05. So 07:10 is early, and 08:10 is late.
    """
    entry = await house.start(WEATHER)
    sky.status = 503
    await until(house, 2, 2)
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["forecasts"]
    saved["good_at"] = at("2026-06-10T02:05").timestamp()
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert LATE not in house.state("sensor", "health")
    assert LATE not in await until(house, 3, 7)
    assert LATE in await until(house, 8, 8)
