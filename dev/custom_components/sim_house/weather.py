# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A forecast that knows the truth, give or take a little."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.weather import (
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .house import SimEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add it."""
    add([SimWeather(entry.runtime_data, "house", "weather", "Weather")])


class SimWeather(SimEntity, WeatherEntity):
    """Hourly forecast for two days."""

    platform_domain = "weather"
    _attr_native_temperature_unit = "°C"
    _attr_supported_features = WeatherEntityFeature.FORECAST_HOURLY

    @property
    def condition(self) -> str:
        """Sunny or not."""
        return self._word(self.sim.model.clouds(dt_util.now()))

    @property
    def native_temperature(self) -> float:
        """Outside."""
        return round(self.sim.model.outdoor, 1)

    @staticmethod
    def _word(cloud: float) -> str:
        return "sunny" if cloud < 0.2 else "partlycloudy" if cloud < 0.6 else "cloudy"

    async def async_forecast_hourly(self) -> list[Forecast]:
        """Two days of hours."""
        model = self.sim.model
        start = dt_util.now().replace(minute=0, second=0, microsecond=0)
        result = []
        for hour in range(48):
            when = dt_util.as_local(dt_util.as_utc(start) + timedelta(hours=hour))
            cloud = model.clouds(when)
            result.append(
                Forecast(
                    datetime=when.isoformat(),
                    condition=self._word(cloud),
                    native_temperature=round(model.temperature(when), 1),
                    cloud_coverage=round(cloud * 100),
                )
            )
        return result
