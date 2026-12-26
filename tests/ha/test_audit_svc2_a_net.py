# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Where a forecast request goes, and how much answer is read."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from yarl import URL

from custom_components.hecs import providers

from .common import sun_payload

Answer = Callable[[web.Request], Awaitable[web.StreamResponse]]


@contextlib.asynccontextmanager
async def server(answer: Answer) -> AsyncIterator[URL]:
    """A real web server on this computer only."""
    app = web.Application()
    app.router.add_get("/v1/forecast", answer)
    async with TestServer(app, host="127.0.0.1") as running:
        yield running.make_url("/v1/forecast")


async def refresh(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, url: URL
) -> providers.Forecasts:
    """One round of forecasts, asked of this address in place of Open-Meteo."""
    monkeypatch.setattr(providers, "OPEN_METEO_URL", str(url))
    forecasts = providers.Forecasts(hass, {"open_meteo": True})
    await forecasts.async_refresh(1000.0)
    return forecasts


@pytest.mark.usefixtures("socket_enabled", "place")
async def test_security_08_a_redirect_does_not_carry_the_location_away(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The location goes to Open-Meteo, and to no other address it points at."""
    asked: list[str] = []
    elsewhere: list[dict[str, str]] = []

    async def other(request: web.Request) -> web.Response:
        elsewhere.append(dict(request.query))
        return web.json_response(sun_payload(dt_util.now()))

    async with server(other) as target:

        async def moved(request: web.Request) -> web.Response:
            asked.append(request.query["latitude"])
            raise web.HTTPFound(target.with_query(request.query_string))

        async with server(moved) as first:
            forecasts = await refresh(hass, monkeypatch, first)
    assert asked == ["-20.00"]
    assert elsewhere == []
    assert forecasts.problems == {"open_meteo": "Open-Meteo answered 302"}


@pytest.mark.usefixtures("socket_enabled", "place")
@pytest.mark.parametrize(
    ("extra", "problems"),
    [(0, {}), (3_000_000, {"open_meteo": "Open-Meteo sent too much"})],
)
async def test_security_08_an_answer_that_is_far_too_big_is_refused(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    extra: int,
    problems: dict[str, str],
) -> None:
    """Four days of weather are a few thousand letters. Three million are refused."""

    async def padded(_request: web.Request) -> web.Response:
        text = json.dumps(sun_payload(dt_util.now()))
        assert len(text) < 20_000
        return web.Response(text=text + " " * extra, content_type="application/json")

    async with server(padded) as url:
        forecasts = await refresh(hass, monkeypatch, url)
    assert forecasts.problems == problems
    # 96 hours of weather, or none at all.
    assert len(forecasts.weather) == (96 if not extra else 0)
