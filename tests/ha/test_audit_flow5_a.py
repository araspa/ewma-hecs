# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What set-up says before the owner agrees, and what it fills in by itself."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs import detect, providers, readings, second_opinion
from custom_components.hecs.core.solar import SolarArray

EN = json.loads(
    (
        Path(__file__).parents[2] / "custom_components/hecs/translations/en.json"
    ).read_text(encoding="utf-8")
)
ONE = "sensor.test_total_power"
TWO = "sensor.test_other_power"
IN = "sensor.test_charging_power"


def _watts(hass: HomeAssistant, **states: str) -> None:
    """Give each named test sensor a reading in watts."""
    for name, value in states.items():
        hass.states.async_set(f"sensor.{name}", value, {"unit_of_measurement": "W"})


def _found(hass: HomeAssistant, *sources: dict[str, Any]) -> dict[str, Any]:
    """What set-up fills in from these Energy dashboard sources."""
    return detect.from_energy(hass, {"energy_sources": list(sources)})


async def test_lead_233_one_power_sensor_on_two_arrays_is_read_once(
    hass: HomeAssistant,
) -> None:
    """A sensor that several sources of the Energy dashboard name counts once."""
    _watts(
        hass,
        test_total_power="4000",
        test_other_power="1500",
        test_charging_power="0",
    )

    def solar(sensor: str) -> dict[str, Any]:
        return {"type": "solar", "stat_rate": sensor}

    def battery(**power: str) -> dict[str, Any]:
        return {"type": "battery", "power_config": power}

    def reading(found: dict[str, Any], key: str) -> float | None:
        return readings.power(hass, found.get(key))

    # Control: two sensors are two arrays, 4 kW + 1.5 kW.
    assert reading(_found(hass, solar(ONE), solar(TWO)), "solar_power") == 5.5
    # Control: an array without a sensor still leaves the sum unfilled.
    assert "solar_power" not in _found(hass, solar(ONE), {"type": "solar"})

    # One total sensor of 4 kW for both arrays reads 4 kW, not 8 kW.
    assert reading(_found(hass, solar(ONE), solar(ONE)), "solar_power") == 4.0
    # With a third array of its own: 4 kW + 1.5 kW.
    found = _found(hass, solar(ONE), solar(ONE), solar(TWO))
    assert reading(found, "solar_power") == 5.5

    net = battery(stat_rate=ONE)
    assert reading(_found(hass, net, net), "battery_power") == 4.0
    split = battery(stat_rate_from=ONE, stat_rate_to=IN)
    found = _found(hass, split, split)
    assert found["battery_discharge"] == [ONE]
    assert found["battery_charge"] == [IN]


async def test_lead_233_one_forecast_on_two_arrays_is_added_once(
    hass: HomeAssistant,
) -> None:
    """A forecast that several arrays of the Energy dashboard name counts once."""
    hass.config.components.add("energy")
    entries = []
    for _ in range(2):
        entry = SimpleNamespace(domain="test_sun", title="Test forecast")
        entries.append(entry)
    # Both test forecasts promise 1000 Wh in the same hour.
    hour = "2026-01-15T12:00:00+00:00"
    platform = AsyncMock(return_value={"wh_hours": {hour: 1000}})

    async def total(*arrays: str) -> float:
        sources = [
            {"type": "solar", "config_entry_solar_forecast": [name]} for name in arrays
        ]
        options = {
            "has_solar": True,
            "forecast_entries": _found(hass, *sources)["forecast_entries"],
        }
        forecasts = providers.Forecasts(hass, options)
        known = dict(zip(("first", "second"), entries, strict=True))
        with (
            patch(
                "homeassistant.components.energy.websocket_api."
                "async_get_energy_platforms",
                AsyncMock(return_value={"test_sun": platform}),
            ),
            patch.object(hass.config_entries, "async_get_entry", known.get),
        ):
            await forecasts.async_refresh(1000.0)
        return sum(forecasts.solar["test_sun"].values())

    # Control: two forecasts are two roofs, so they add up to 2 kWh.
    assert round(await total("first", "second"), 6) == 2.0
    # One forecast named by both arrays is 1 kWh, not 2 kWh.
    assert round(await total("first", "first"), 6) == 1.0


def test_lead_234_the_sun_forecast_switch_says_the_location_is_sent() -> None:
    """A switch that sends the home's location says so before the owner agrees."""
    # The request really carries the place, rounded to two decimals (about 1 km).
    north = 1 + 2345 / 10000
    sent = providers.open_meteo_params(SolarArray("a", 1.0, 20.0, 0.0), north, north)
    assert [sent["latitude"], sent["longitude"]] == ["1.23", "1.23"]
    for flow in ("config", "options"):
        steps = EN[flow]["step"]
        # Control: the page Your house has the same switch and already says it.
        assert "sends your location" in steps["house"]["data_description"]["open_meteo"]
        text = steps["forecast"]["data_description"]["open_meteo"]
        assert "sends your location, rounded to about a kilometre" in text


def test_lead_217_the_review_consent_names_the_energy_of_switched_loads() -> None:
    """The text under the nightly review box names the loads whose energy is sent."""
    day = "2026-01-15"
    look = SimpleNamespace(
        day=day, paid=1.0, perfect=0.5, simple=2.0, short=0.3, spare=0.2
    )
    noon = dt_util.start_of_local_day(date(2026, 1, 15)) + timedelta(hours=12)
    row = SimpleNamespace(
        ts=noon.timestamp(),
        pv=2.0,
        load=3.5,
        base_load=0.5,
        ev=1.0,
        flex=2.4,  # what a load that HECS can switch used in this hour
        grid_in=1.9,
        grid_out=0.0,
        price_in=0.3,
        soc=50.0,
        complete=True,
    )
    hub = SimpleNamespace(
        hindsight=[look],
        review={"day": day},
        ledger=SimpleNamespace(between=lambda _start, _end: [row]),
        cars={},
        use_known=lambda _row: True,
    )
    question = second_opinion.build_review(hub)  # type: ignore[arg-type]
    assert question is not None
    assert "loads HECS can switch 2.4" in question
    for flow in ("config", "options"):
        sharing = EN[flow]["step"]["ai_settings"]["sections"]["sharing"]
        told = sharing["data_description"]["ai_review"]
        # Control: what the text already named stays named.
        for word in ("solar", "battery", "imports", "exports", "prices", "car"):
            assert word in told
        assert "the loads HECS can switch" in told
