# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Where the sun and the weather come from, and what happens when they do not."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from .common import House, at, hours


def kwh(house: House, key: str) -> float:
    """One of the solar sensors."""
    return float(house.state("sensor", key))


async def test_open_meteo(house: House, sky: Any) -> None:
    """5 kW of panels under a smooth 800 W/m2 day."""
    await house.start()
    assert 22 < kwh(house, "solar_tomorrow") < 31
    assert kwh(house, "solar_today") == pytest.approx(
        kwh(house, "solar_tomorrow"), 0.05
    )
    (_, url, *_), *_ = sky.mocker.mock_calls
    # About a kilometre is precise enough, and nothing else about the house is sent.
    assert url.query["latitude"] == "-20.00"
    assert url.query["longitude"] == "147.00"
    assert set(url.query) == {
        "latitude",
        "longitude",
        "hourly",
        "tilt",
        "azimuth",
        "wind_speed_unit",
        "timeformat",
        "past_days",
        "forecast_days",
    }


async def test_location_is_rounded(hass: HomeAssistant, house: House, sky: Any) -> None:
    place = {"latitude": -20.123456, "longitude": 147.987654}  # privacy: ok
    await hass.config.async_update(**place)
    await house.start()
    (_, url, *_), *_ = sky.mocker.mock_calls
    assert url.query["latitude"] == "-20.12"
    assert url.query["longitude"] == "147.99"


async def test_two_roofs_add_up(house: House, sky: Any) -> None:
    roof = {"name": "Roof", "kwp": 5.0, "tilt": 20.0, "azimuth": 0.0}
    await house.start({"arrays": [roof, {**roof, "name": "Shed"}]})
    assert sky.asked == 2
    assert 44 < kwh(house, "solar_tomorrow") < 62


async def test_the_inverter_limits_the_sun(house: House) -> None:
    await house.start({"solar_limit": 1.0})
    assert kwh(house, "solar_tomorrow") < 12


@pytest.mark.parametrize("status", [429, 500])
async def test_old_forecasts_are_kept(house: House, sky: Any, status: int) -> None:
    """Too many requests means leaving them alone for three hours."""
    await house.start()
    before = kwh(house, "solar_tomorrow")
    assert sky.asked == 1
    sky.status = status
    await house.jump(at("2026-06-10T02:05"))
    assert sky.asked == 2
    assert kwh(house, "solar_tomorrow") == pytest.approx(before, 0.05)
    await house.jump(at("2026-06-10T02:30"))
    assert sky.asked == (2 if status == 429 else 3)
    sky.status = 200
    await house.jump(at("2026-06-10T05:10"))
    assert sky.asked == (3 if status == 429 else 4)
    assert house.state("binary_sensor", "problem") == "off"


async def test_a_long_silence_is_reported(house: House, sky: Any) -> None:
    await house.start()
    sky.status = 500
    await house.jump(at("2026-06-10T08:00"))
    await house.tick()
    assert "No new forecast" in house.state("sensor", "health")
    assert "500" in house.state("sensor", "health")


async def test_nonsense_is_survived(house: House, sky: Any) -> None:
    await house.start()
    before = kwh(house, "solar_tomorrow")
    sky.mocker.clear_requests()
    sky.mocker.get("https://api.open-meteo.com/v1/forecast", text="<html>busy</html>")
    await house.jump(at("2026-06-10T02:05"))
    sky.mocker.clear_requests()
    sky.mocker.get("https://api.open-meteo.com/v1/forecast", json=["what"])
    await house.jump(at("2026-06-10T02:25"))
    sky.mocker.clear_requests()
    sky.mocker.get(
        "https://api.open-meteo.com/v1/forecast",
        json={"hourly": {"time": ["x"], "global_tilted_irradiance": [None]}},
    )
    await house.jump(at("2026-06-10T02:45"))
    assert kwh(house, "solar_tomorrow") == pytest.approx(before, 0.05)


def forecaster(hass: HomeAssistant, domain: str, answers: dict[str, Any]) -> list[str]:
    """An integration such as Forecast.Solar, one answer per config entry."""
    mock_integration(hass, MockModule(domain))

    async def ask(_hass: HomeAssistant, entry_id: str) -> Any:
        answer = answers[entry_id]
        return answer() if callable(answer) else answer

    mock_platform(hass, f"{domain}.energy", Mock(async_get_solar_forecast=ask))
    hass.config.components.add(domain)
    for name in answers:
        MockConfigEntry(domain=domain, entry_id=name, title=name).add_to_hass(hass)
    return list(answers)


def flat_day(wh: float) -> dict[str, Any]:
    """The same energy in each of ten hours tomorrow."""
    start = at("2026-06-11T07:00")
    return {"wh_hours": {(start + hours(i)).isoformat(): wh for i in range(10)}}


async def test_other_forecasters(hass: HomeAssistant, house: House, sky: Any) -> None:
    """Two roofs of one forecaster add up, also without Open-Meteo."""
    names = forecaster(
        hass, "test_solar", {"east": flat_day(1000), "west": flat_day(500)}
    )
    await house.start({"open_meteo": False, "forecast_entries": names})
    assert sky.asked == 0
    assert kwh(house, "solar_tomorrow") == pytest.approx(15)


async def test_forecasters_are_averaged(hass: HomeAssistant, house: House) -> None:
    names = forecaster(hass, "test_solar", {"roof": flat_day(1000)})
    await house.start()
    alone = kwh(house, "solar_tomorrow")
    assert house.entry
    await hass.config_entries.async_remove(house.entry.entry_id)
    await house.start({"forecast_entries": names})
    assert 10 < kwh(house, "solar_tomorrow") < alone


async def test_a_forecaster_that_is_down_is_named(
    hass: HomeAssistant, house: House
) -> None:
    answer: Any = flat_day(1000)
    names = forecaster(hass, "test_solar", {"roof": lambda: answer})
    await house.start({"open_meteo": False, "forecast_entries": names})
    answer = None
    for hour in range(2, 9):
        await house.jump(at(f"2026-06-10T{hour:02}:10"))
    assert kwh(house, "solar_tomorrow") == pytest.approx(10)
    assert "roof" in house.state("sensor", "health")


async def test_weather_from_home_assistant(hass: HomeAssistant, house: House) -> None:
    """A weather entity is enough for the house forecast. 40 degrees needs cooling."""
    warm = 40.0

    async def forecasts(_call: ServiceCall) -> dict[str, Any]:
        start = at("2026-06-10T01:00")
        return {
            "weather.test": {
                "forecast": [
                    {
                        "datetime": (start + hours(i)).isoformat(),
                        "temperature": warm,
                        "cloud_coverage": 0,
                    }
                    for i in range(48)
                ]
            }
        }

    hass.services.async_register(
        "weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY
    )
    await house.start({"open_meteo": False, "weather": "weather.test"})
    hot = kwh(house, "load_tomorrow")
    warm = 20.0
    await house.jump(at("2026-06-10T02:05"))
    await house.minutes(6)
    assert hot > kwh(house, "load_tomorrow") + 5
    outlook = house.hub.forecasts.outlook(at("2026-06-11T12:10").timestamp())
    assert outlook
    assert 0.5 < outlook[1] <= 1
    night = house.hub.forecasts.outlook(at("2026-06-11T00:10").timestamp())
    assert night
    assert night[1] == 0


async def test_no_forecast_at_all(house: House, sky: Any) -> None:
    """The house still runs, on averages."""
    await house.start({"open_meteo": False, "arrays": []})
    await house.jump(at("2026-06-10T09:00"))
    await house.minutes(3)
    assert sky.asked == 0
    assert house.state("binary_sensor", "problem") == "off"
    assert house.state("sensor", "why") not in ("unknown", "unavailable")
