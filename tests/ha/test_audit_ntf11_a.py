# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The forecast question, and a sensor or forecast that was saved twice."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import bootstrap, providers, readings
from custom_components.hecs.const import (
    CONF_GRID_POWER,
    CONF_HAS_SOLAR,
    CONF_SOLAR_POWER,
)

from .common import BASE, House, at
from .conftest import Sky
from .test_forecasts import flat_day, forecaster


async def test_lead_249_a_solar_home_never_asked_hears_of_the_sun_forecast(
    house: House, sky: Sky, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With panels and no forecaster, the message says the sun forecast is missing."""
    monkeypatch.delitem(BASE, "open_meteo")  # a home never asked
    await house.start()
    assert house.hub.has_solar
    assert not house.hub.forecasts.solar  # there really is no sun forecast
    assert sky.asked == 0
    said = house.hub.data.problems["forecast"]
    missing = said.split(". ")[0]  # the sentence that says what is missing
    assert "temperature" in missing  # control: this one was always named
    assert "sun" in missing


async def test_lead_254_a_sensor_saved_twice_is_read_once(
    hass: HomeAssistant,
) -> None:
    """A live power sensor that is listed twice counts once."""
    hass.states.async_set("sensor.roof", "2000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.shed", "1000", {"unit_of_measurement": "W"})
    # Control: two different sensors still add up, 2 + 1 = 3 kW.
    two = readings.power(hass, ["sensor.roof", "sensor.shed"])
    assert two == pytest.approx(3.0)
    assert readings.power(hass, ["sensor.roof", "sensor.roof"]) == pytest.approx(2.0)


async def test_lead_254_history_counts_a_sensor_saved_twice_once() -> None:
    """The first learning counts a history sensor that is listed twice once."""
    hour = int(at("2026-06-09T12:00").timestamp())
    means = {"sensor.roof": {hour: 2.0}, "sensor.grid": {hour: 0.5}}
    options = {
        CONF_HAS_SOLAR: True,
        CONF_SOLAR_POWER: ["sensor.roof", "sensor.roof"],
        CONF_GRID_POWER: ["sensor.grid", "sensor.grid"],
    }
    (row,) = bootstrap.build_rows(means, options, [], [])
    # 2 kW of sun and 0.5 kW bought for one hour, so the house used 2.5 kWh.
    assert (row.pv, row.grid_in, row.load) == pytest.approx((2.0, 0.5, 2.5))


async def test_lead_254_a_forecast_saved_twice_is_added_once(
    hass: HomeAssistant,
) -> None:
    """A sun forecast that is listed twice gives its own sun, not double."""
    names = forecaster(hass, "test_solar", {"roof": flat_day(1000)})
    forecasts = providers.Forecasts(
        hass,
        {"open_meteo": False, "has_solar": True, "forecast_entries": names * 2},
    )
    await forecasts.async_refresh(at("2026-06-10T01:00").timestamp())
    # 10 hours of 1 kWh.
    assert sum(forecasts.solar["test_solar"].values()) == pytest.approx(10)
