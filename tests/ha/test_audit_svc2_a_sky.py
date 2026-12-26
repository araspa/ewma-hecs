# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a forecast request gives away about the home."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from custom_components.hecs import assist, providers

from .common import House, at
from .test_forecasts import forecaster

# ------------------------------------------------- what a failed forecast says

# The house in tests/ha/conftest.py stands at -20.0, 147.0.
PRIVATE = ("latitude", "longitude", "147.00", "http", "secret-word")


def refusal(url: URL, status: int, message: str) -> aiohttp.ClientResponseError:
    """What aiohttp raises for an answer that is not a forecast."""
    headers: CIMultiDictProxy[str] = CIMultiDictProxy(CIMultiDict())
    kind = aiohttp.ContentTypeError if status == 200 else aiohttp.ClientResponseError
    return kind(
        aiohttp.RequestInfo(url, "GET", headers, url),
        (),
        status=status,
        message=message,
    )


async def silence(house: House) -> list[str]:
    """Seven hours without a forecast, and every text about it that people meet."""
    for hour in range(2, 9):
        await house.jump(at(f"2026-06-10T{hour:02}:10"))
    return [
        house.state("sensor", "health"),
        *house.attributes("sensor", "health")["problems"],
        *assist.right_now(house.hub)["problems"],
    ]


async def test_security_03_a_failed_forecast_does_not_tell_where_the_home_is(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The reason a forecast failed never holds the address with the location."""
    caplog.set_level(logging.DEBUG, "custom_components.hecs")
    await house.start()
    sky.mocker.clear_requests()

    async def portal(_method: str, url: URL, _data: object) -> None:
        raise refusal(url, 200, "Attempt to decode JSON with unexpected mimetype")

    sky.mocker.get(providers.OPEN_METEO_URL, side_effect=portal)
    texts = await silence(house)
    assert [t for t in texts for word in PRIVATE if word in t] == []
    # It still says that the forecast is missing, and from whom.
    assert len(texts) == 3
    assert all("No new forecast for over 6 hours (open_meteo: " in t for t in texts)
    ours = [r.getMessage() for r in caplog.records if "hecs" in r.name]
    assert [t for t in ours if "latitude" in t] == []


@pytest.mark.parametrize("wrapped", [False, True])
async def test_security_03_another_forecaster_does_not_tell_its_key(
    hass: HomeAssistant, house: House, wrapped: bool
) -> None:
    """The address another forecaster asked, with its key, stays out of the text."""

    def refused() -> None:
        err = refusal(URL("https://solar.example/roof?key=secret-word"), 403, "No")
        raise HomeAssistantError(str(err)) if wrapped else err

    names = forecaster(hass, "test_solar", {"roof": refused})
    await house.start({"open_meteo": False, "forecast_entries": names})
    texts = await silence(house)
    assert [t for t in texts for word in PRIVATE if word in t] == []
    assert all("(solar_forecasts: " in t for t in texts)


@pytest.mark.parametrize("wrapped", [False, True])
async def test_security_03_too_many_questions_is_still_named(
    hass: HomeAssistant, house: House, wrapped: bool
) -> None:
    """The guide tells people to look for 429, so that number stays in the text."""

    def refused() -> None:
        err = refusal(URL("https://solar.example/roof"), 429, "Slow down")
        raise HomeAssistantError(str(err)) if wrapped else err

    names = forecaster(hass, "test_solar", {"roof": refused})
    await house.start({"open_meteo": False, "forecast_entries": names})
    assert "429" in house.hub.forecasts.problems["solar_forecasts"]


async def test_security_03_a_plain_reason_is_kept(house: House, sky: Any) -> None:
    """A reason in HECS's own words has nothing private in it, and stays whole."""
    await house.start()
    sky.status = 503
    texts = await silence(house)
    told = "No new forecast for over 6 hours (open_meteo: Open-Meteo answered 503)"
    assert texts == [told] * 3
