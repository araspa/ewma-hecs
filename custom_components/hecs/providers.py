# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fetches solar and weather forecasts and turns them into half-hour slots."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from itertools import pairwise
from math import radians, sin
from statistics import median
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_ARRAYS,
    CONF_FORECAST_ENTRIES,
    CONF_HAS_SOLAR,
    CONF_OPEN_METEO,
    CONF_SOLAR_LIMIT,
    CONF_WEATHER,
    FORECAST_EVERY_S,
)
from .core.solar import SolarArray, panel_power

_LOGGER = logging.getLogger(__name__)

# Percent of the sky covered, for weather services that give a word and no number.
CLOUD_BY_CONDITION = {
    "sunny": 5.0,
    "clear-night": 5.0,
    "windy": 20.0,
    "partlycloudy": 45.0,
    "windy-variant": 60.0,
    "fog": 70.0,
    "cloudy": 85.0,
    "rainy": 90.0,
    "snowy": 90.0,
    "snowy-rainy": 90.0,
    "hail": 90.0,
    "lightning": 90.0,
    "lightning-rainy": 95.0,
    "pouring": 95.0,
}

OPEN_METEO = "open_meteo"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
NOT_ASKED = (
    "nothing is sent until you say so, so there is no built-in forecast of the sun "
    "or the temperature. Turn on Use the built-in forecast in Configure, under Your "
    "house, or fill in Weather there for the temperature"
)
SLOT_S = 1800
RETRY_S = 900
BLOCKED_S = 3 * 3600
ANSWER_WITHIN_S = 60
TIMEOUT = aiohttp.ClientTimeout(total=20)
MAX_BYTES = 1024 * 1024  # one answer; four days of weather are a few kilobytes

Slots = dict[int, float]


class ForecastError(HomeAssistantError):
    """A forecast could not be fetched."""


class MissingForecastError(ForecastError):
    """Some forecasters gave nothing. One that needs a rest has a rest of its own."""


def _reason(err: Exception) -> str:
    """Why it failed, never with the address asked: that holds the home's location."""
    text = re.sub(r"\S*://\S*", "address left out", str(err))
    return text or type(err).__name__


def slots_from_wh(table: Mapping[str, float | int]) -> Slots:
    """Turn {time: Wh in the period starting then} into kWh per half hour."""
    points = sorted(
        (int(when.timestamp()), float(wh))
        for key, wh in table.items()
        if (when := dt_util.parse_datetime(str(key))) is not None
    )
    if not points:
        return {}
    gaps = [b[0] - a[0] for a, b in pairwise(points)]
    period = int(min(median(gaps), 3600)) if gaps else 3600
    result: Slots = {}
    for start, wh in points:
        for second in range(0, period, 300):  # five-minute pieces fit any period
            slot = (start + second) // SLOT_S * SLOT_S
            piece = wh / 1000 * min(300, period) / period
            result[slot] = result.get(slot, 0.0) + piece
    return result


def open_meteo_params(
    array: SolarArray, latitude: float, longitude: float, forecast_days: int = 3
) -> dict[str, str]:
    """The request. The location is rounded to about a kilometre."""
    # Open-Meteo counts from south: -90 is east, 90 is west, 180 is north.
    azimuth = array.azimuth % 360 - 180
    return {
        "latitude": f"{latitude:.2f}",
        "longitude": f"{longitude:.2f}",
        "hourly": "global_tilted_irradiance,shortwave_radiation,"
        "temperature_2m,wind_speed_10m",
        "tilt": f"{array.tilt:.0f}",
        "azimuth": f"{azimuth:.0f}",
        "wind_speed_unit": "ms",
        "timeformat": "unixtime",
        "past_days": "1",
        "forecast_days": str(forecast_days),
    }


def parse_open_meteo(
    array: SolarArray, payload: Mapping[str, Any]
) -> tuple[Slots, dict[int, tuple[float, float]]]:
    """(kWh per half hour, {hour: (temperature, sun 0..1)}).

    Each value is the mean of the hour that ends at its time.
    """
    hourly = payload.get("hourly") or {}
    solar: Slots = {}
    weather: dict[int, tuple[float, float]] = {}
    rows = zip(
        hourly.get("time") or [],
        hourly.get("global_tilted_irradiance") or [],
        hourly.get("shortwave_radiation") or [],
        hourly.get("temperature_2m") or [],
        hourly.get("wind_speed_10m") or [],
        strict=False,
    )
    for time, gti, flat, t_air, wind in rows:
        if None in (time, gti, flat, t_air, wind):
            continue
        start = int(time) - 3600
        kw = panel_power(array.kwp, gti, t_air, wind)
        solar[start] = solar[start + SLOT_S] = kw / 2
        weather[start] = (float(t_air), min(max(flat / 1000, 0.0), 1.2))
    return solar, weather


class Forecasts:
    """Holds the latest forecasts. Old data is kept when a refresh fails."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Read the options. Nothing is fetched yet."""
        self.hass = hass
        self.solar: dict[str, Slots] = {}
        self.weather: dict[int, tuple[float, float]] = {}
        self.problems: dict[str, str] = {}
        self.fetched_at = 0.0
        self.good_at = 0.0
        self._next: dict[str, float] = {}
        # The request holds the home's location, so no answer means no.
        self._open_meteo = bool(options.get(CONF_OPEN_METEO, False))
        self._arrays = [SolarArray(**a) for a in options.get(CONF_ARRAYS) or ()]
        # A forecast that was saved twice is added once.
        self._entries = list(dict.fromkeys(options.get(CONF_FORECAST_ENTRIES) or ()))
        self._weather_entity = options.get(CONF_WEATHER)
        # Never asked, and no weather entity to stand in.
        self._unasked = (
            options.get(CONF_OPEN_METEO) is None and not self._weather_entity
        )
        self._limit = float(options.get(CONF_SOLAR_LIMIT) or 0)
        # With panels, only a new forecast of the sun counts as a new forecast.
        self._wants_sun = bool(options.get(CONF_HAS_SOLAR)) and bool(
            self._entries or (self._open_meteo and self._arrays)
        )
        self._key = repr((self._arrays, sorted(self._entries), self._limit))

    def due(self, now: float) -> bool:
        """Whether it is time to refresh."""
        self.good_at = min(self.good_at, now)
        if self.fetched_at > now:
            # Fetched while the clock was ahead, so nobody knows how old it is.
            return True
        return now - self.fetched_at >= FORECAST_EVERY_S or (
            bool(self.problems) and now - self.fetched_at >= RETRY_S
        )

    async def async_refresh(self, now: float) -> None:
        """Refresh every source. One failing source never stops the others."""
        self.fetched_at = now
        if not self.good_at:  # new, so nobody has waited for a forecast yet
            self.good_at = now
        self.problems.clear()
        if self._open_meteo:
            await self._guard(OPEN_METEO, now, self._refresh_open_meteo)
        elif self._unasked:
            self.problems[OPEN_METEO] = NOT_ASKED
        elif not self._entries:
            self.good_at = now  # nothing to wait for
        if self._entries:
            await self._guard("solar_forecasts", now, self._refresh_platforms)
        # The weather entity stands in when Open-Meteo is off, and when it is down.
        if self._weather_entity and (
            not self._open_meteo or OPEN_METEO in self.problems
        ):
            await self._guard("weather", now, self._refresh_weather)
        oldest = now - 2 * 86400
        self.weather = {k: v for k, v in self.weather.items() if k >= oldest}
        for name, table in self.solar.items():
            self.solar[name] = {k: v for k, v in table.items() if k >= oldest}

    async def _guard(self, name: str, now: float, job: Any) -> None:
        # A longer wait than this was set while the clock was ahead.
        if 0 < self._next.get(name, 0) - now <= BLOCKED_S:
            self.problems[name] = "waiting before asking again"
            return
        try:
            async with asyncio.timeout(ANSWER_WITHIN_S):
                await job()
            if not self._wants_sun:
                self.good_at = now
        except (HomeAssistantError, aiohttp.ClientError, TimeoutError) as err:
            self.problems[name] = _reason(err)
            _LOGGER.debug("Forecast %s failed: %s", name, self.problems[name])
            if "429" in str(err) and not isinstance(err, MissingForecastError):
                self._next[name] = now + BLOCKED_S
        except Exception as err:  # a forecast must never stop the house
            self.problems[name] = f"unexpected answer ({type(err).__name__})"
            _LOGGER.debug("Forecast %s could not be read", name, exc_info=True)

    async def _refresh_open_meteo(self) -> None:
        session = async_get_clientsession(self.hass)
        # A house without panels still gets the weather.
        arrays = self._arrays or [SolarArray("none", 0.0, 0.0, 0.0)]
        total: Slots = {}
        weather: dict[int, tuple[float, float]] = {}
        for array in arrays:
            params = open_meteo_params(
                array, self.hass.config.latitude, self.hass.config.longitude
            )
            # No redirects: the location goes to Open-Meteo and nobody else.
            async with session.get(
                OPEN_METEO_URL, params=params, timeout=TIMEOUT, allow_redirects=False
            ) as response:
                if response.status != HTTPStatus.OK:
                    raise ForecastError(f"Open-Meteo answered {response.status}")
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > MAX_BYTES:  # read no further than this
                        raise ForecastError("Open-Meteo sent too much")
            solar, weather = parse_open_meteo(array, json.loads(body))
            if not weather:
                raise ForecastError("Open-Meteo sent no data")
            for slot, kwh in solar.items():
                total[slot] = total.get(slot, 0.0) + kwh
        self.weather.update(weather)
        if self._arrays:
            self._store(OPEN_METEO, total)
            self.good_at = self.fetched_at

    async def _refresh_platforms(self) -> None:
        """Forecasts from Solcast, Forecast.Solar and others, via the Energy panel."""
        # Imported late: the energy integration is optional.
        from homeassistant.components.energy.websocket_api import (  # noqa: PLC0415
            async_get_energy_platforms,
        )

        platforms = await async_get_energy_platforms(self.hass)
        totals: dict[str, Slots] = {}
        missing = []
        short: set[str | None] = set()  # an entry is missing; None fits any domain
        for entry_id in self._entries:
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain not in platforms:
                missing.append(entry.title if entry else "a removed forecast")
                short.add(entry.domain if entry else None)
                continue
            slots, why = await self._ask_platform(platforms[entry.domain], entry_id)
            if not slots:
                missing.append(f"{entry.title} ({why})" if why else entry.title)
                short.add(entry.domain)
                continue
            # Two entries of one integration are two roofs, so they add up.
            table = totals.setdefault(entry.domain, {})
            for slot, kwh in slots.items():
                table[slot] = table.get(slot, 0.0) + kwh
        for domain, table in totals.items():
            if domain in short:
                continue  # half a roof is not the roof, so the last whole one stays
            self._store(domain, table)
            # One forecaster that knows the whole roof is enough.
            if None not in short:
                self.good_at = self.fetched_at
        if missing:
            raise MissingForecastError(f"No forecast from {', '.join(missing)}")

    async def _ask_platform(self, ask: Any, entry_id: str) -> tuple[Slots, str]:
        """(What one forecaster says, why it says nothing). It never raises.

        An error here would throw away the answers of the other forecasters.
        """
        if 0 < self._next.get(entry_id, 0) - self.fetched_at <= BLOCKED_S:
            return {}, "waiting before asking again"
        try:
            # One that hangs leaves time for the ones after it.
            async with asyncio.timeout(ANSWER_WITHIN_S / len(self._entries)):
                answer = await ask(self.hass, entry_id)
            return slots_from_wh((answer or {}).get("wh_hours") or {}), ""
        except (HomeAssistantError, aiohttp.ClientError, TimeoutError) as err:
            why = _reason(err)
            if "429" in str(err):  # only this one asked for a rest
                self._next[entry_id] = self.fetched_at + BLOCKED_S
        except Exception as err:  # a forecast must never stop the house
            why = f"unexpected answer ({type(err).__name__})"
        _LOGGER.debug("Forecast %s failed: %s", entry_id, why)
        return {}, why

    async def _refresh_weather(self) -> None:
        answer = await self.hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": self._weather_entity, "type": "hourly"},
            blocking=True,
            return_response=True,
        )
        data: Any = (answer or {}).get(str(self._weather_entity)) or {}
        unit = self.hass.config.units.temperature_unit
        table: dict[int, tuple[float, float]] = {}
        for item in data.get("forecast") or ():
            when = dt_util.parse_datetime(str(item.get("datetime")))
            t_air = item.get("temperature")
            if when is None or not isinstance(t_air, int | float):
                continue
            t_c = TemperatureConverter.convert(float(t_air), unit, "°C")
            cloud = item.get("cloud_coverage")
            if not isinstance(cloud, int | float):
                # Some services, the Bureau of Meteorology among them, only say
                # "sunny" or "cloudy". That still beats one guess for every hour.
                cloud = CLOUD_BY_CONDITION.get(str(item.get("condition")), 40.0)
            cloud = float(cloud)
            start = int(when.timestamp()) // 3600 * 3600
            table[start] = (t_c, self._clear_sky(start) * (1 - 0.7 * cloud / 100))
        if not table:
            raise ForecastError("The weather entity has no hourly forecast")
        self.weather.update(table)

    def _clear_sky(self, hour: int) -> float:
        """Sun strength 0..1 from the sun's height, in the middle of the hour."""
        # Imported late because only this fallback needs it.
        from astral import Observer  # noqa: PLC0415
        from astral.sun import elevation  # noqa: PLC0415

        observer = Observer(self.hass.config.latitude, self.hass.config.longitude)
        middle = datetime.fromtimestamp(hour, UTC) + timedelta(minutes=30)
        return max(sin(radians(elevation(observer, middle))), 0.0)

    def _store(self, name: str, table: Slots) -> None:
        if self._limit > 0:
            table = {k: min(v, self._limit / 2) for k, v in table.items()}
        self.solar[name] = {**self.solar.get(name, {}), **table}

    def outlook(self, ts: float) -> tuple[float, float] | None:
        """(temperature, sun) for a moment, or None."""
        return self.weather.get(int(ts) // 3600 * 3600)

    def dump(self) -> dict[str, Any]:
        """Saved so a restart never has to ask the forecasters again."""
        return {
            "solar": {
                n: {str(k): round(v, 4) for k, v in t.items()}
                for n, t in self.solar.items()
            },
            "weather": {str(k): list(v) for k, v in self.weather.items()},
            "key": self._key,
            "fetched_at": self.fetched_at,
            "good_at": self.good_at,
        }

    def load(self, data: Any) -> None:
        """Restore saved forecasts."""
        if not isinstance(data, dict) or data.get("key") != self._key:
            return  # the roof or the forecasters were changed in the settings
        known = {OPEN_METEO} if self._open_meteo and self._arrays else set()
        for entry_id in self._entries:
            if entry := self.hass.config_entries.async_get_entry(entry_id):
                known.add(entry.domain)
        try:
            self.solar = {
                n: {int(k): float(v) for k, v in t.items()}
                for n, t in data["solar"].items()
                if n in known
            }
            self.weather = {
                int(k): (float(v[0]), float(v[1])) for k, v in data["weather"].items()
            }
            self.good_at = float(data["good_at"])
            # Settings may have changed, so only a complete set counts as fresh.
            if known <= set(self.solar) and self.weather:
                self.fetched_at = float(data["fetched_at"])
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            self.solar, self.weather = {}, {}
