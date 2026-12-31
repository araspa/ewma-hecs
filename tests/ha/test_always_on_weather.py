# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A cold week is not something left on, and heating without a meter is named."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .insight_helpers import restart_with, saved_day
from .test_alerts import PHONE, Phone
from .test_always_on import DAY, resting


@pytest.fixture
def phone(hass: HomeAssistant) -> Phone:
    """A phone that collects the messages."""
    return Phone(hass)


def history(last: date, *nights: tuple[float, float]) -> list[HourRow]:
    """Finished days up to `last`, each with its use in kW and the temperature."""
    rows: list[HourRow] = []
    for back, (kw, t_out) in zip(range(len(nights) - 1, -1, -1), nights, strict=True):
        day = last - timedelta(days=back)
        rows += saved_day(day, load=kw, grid_in=kw, t_out=t_out)
    return rows


async def start(house: House, storage: dict[str, Any], *nights: Any) -> None:
    house.freezer.move_to(at("2026-06-10T10:00"))
    await restart_with(
        house,
        storage,
        rows=history(DAY, *nights),
        store=resting(*(kw for kw, _ in nights)),
        notify=[PHONE],
        alerts=["health"],
    )
    await house.minutes(5)


MILD, COLD = (0.32, 12.0), (0.44, 6.0)


async def test_a_cold_week_is_not_told(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    """The last cold nights before took as much, so nothing new is left on."""
    await start(house, hass_storage, *[MILD] * 18, *[COLD] * 10)
    assert house.attributes("sensor", "always_on")["rising"] is False
    assert [m for m in phone.got if "at rest" in m] == []


async def test_the_first_cold_week_waits(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    """Such nights were never seen: unknown, and no message."""
    await start(house, hass_storage, *[MILD] * 21, *[COLD] * 7)
    assert house.attributes("sensor", "always_on")["rising"] is None
    assert [m for m in phone.got if "at rest" in m] == []


async def test_a_rise_in_the_same_weather_is_told(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    await start(house, hass_storage, *[MILD] * 21, *[(0.52, 12.0)] * 7)
    assert house.attributes("sensor", "always_on")["rising"] is True
    assert [m for m in phone.got if "at rest" in m] == [
        "The house now uses 200 W more at rest than it did. Something new is left on."
    ]


def heated(count: int) -> list[tuple[float, float]]:
    """Days between 6 and 18 °C with a heater of 50 W a degree below 16 °C."""
    outside = [6.0 + abs(day % 13 - 6) * 2 for day in range(count)]
    return [(0.3 + 0.05 * max(16 - t, 0), t) for t in outside]


@pytest.mark.parametrize("fahrenheit", [False, True])
async def test_heating_without_a_meter_is_listed(
    house: House, hass: HomeAssistant, hass_storage: dict[str, Any], fahrenheit: bool
) -> None:
    """In the home's own degrees, with what it cost and not as a saving."""
    if fahrenheit:
        hass.config.units = US_CUSTOMARY_SYSTEM
    await start(house, hass_storage, *heated(52))
    listed = house.attributes("sensor", "top_saving")["insights"]
    found = [item for item in listed if "heating without a meter" in item["title"]]
    assert len(found) == 1
    # 0.05 kW x 24 h is 1.2 kWh a degree, and 200 degrees below 16 °C in 52 days.
    words = (
        "For each degree below 61 °F outside, the house uses 0.7 kWh more a day."
        if fahrenheit
        else "For each degree below 16 °C outside, the house uses 1.2 kWh more a day."
    )
    assert found[0]["detail"].startswith(words)
    assert "Over the 52 days measured that took 240 kWh and cost " in found[0]["detail"]
    assert "not what you would save" in found[0]["detail"]
    assert found[0]["yearly"] > 0
    assert house.attributes("sensor", "always_on")["weather_w"] is not None
