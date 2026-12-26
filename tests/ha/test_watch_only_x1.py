# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Watch only: with every safety feature set up, HECS never writes to the house."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.guard import WATCH_ONLY, WATCH_ONLY_TEST

from .common import (
    CHARGE_POWER,
    CHARGING,
    DISCHARGE_POWER,
    FRONIUS,
    MODE,
    NORMAL,
    House,
)
from .insight_helpers import restart_with
from .test_curtail import sunny
from .test_storm_watch import STORM, WARNINGS, WEATHER, Forecast

# Actions the test itself runs. Everything else HECS calls is read only.
OURS = {"button.press", "switch.turn_on"}


async def test_watch_only_never_writes_to_the_house(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    forecast = Forecast(hass)
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    # Selling costs money, a storm is warned and a gust is forecast.
    await sunny(
        hass,
        house,
        {
            "watch_only": True,
            "warning_entities": [WARNINGS],
            "gust_weather": WEATHER,
        },
    )
    with pytest.raises(HomeAssistantError, match="watch only"):
        await house.call("switch.turn_on", house.entity("switch", "control"))
    with pytest.raises(HomeAssistantError) as tested:
        await house.call("button.press", house.entity("button", "test_control"))
    assert str(tested.value) == WATCH_ONLY_TEST
    with pytest.raises(HomeAssistantError) as tried:
        await house.call("button.press", house.entity("button", "try_control"))
    assert str(tried.value) == WATCH_ONLY
    await house.minutes(60)
    assert house.state("binary_sensor", "storm_watch") == "on"
    assert house.state("sensor", "control_test") == "not_run"
    assert forecast.asked >= 1
    assert not house.hub.control
    assert house.hub.guard.curtail.state == "off"
    assert house.sent() == []
    others = {
        name
        for name, _ in house.calls
        if name not in OURS and not name.startswith("persistent_notification.")
    }
    assert others <= {"weather.get_forecasts"}
    # The list above lets any switch or button through. Only HECS's own may pass.
    assert house.written() == []


async def test_watch_only_hands_back_once_then_sends_nothing(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A charge HECS started before Watch only went on is handed back, once.

    Leaving it would keep the battery forced, and some inverters never undo
    that themselves. After the one hand back, nothing more is sent.
    """
    await house.add_inverter()
    await house.call("input_select.select_option", MODE, option=CHARGING)
    before = len(house.sent())
    earlier = len(house.written())
    owned = {"battery": {"mode": "charge", "kw": 3.0, "owned": True}}
    await restart_with(house, hass_storage, store=owned, watch_only=True, **FRONIUS)
    await house.minutes(2)
    done = house.written()
    first = house.sent()[before:]
    # The hand back writes to the inverter's three entities and nothing else.
    inverter = {MODE, CHARGE_POWER, DISCHARGE_POWER}
    assert {data.get("entity_id") for _, data in done[earlier:]} <= inverter
    assert ("input_select.select_option", {"entity_id": MODE, "option": NORMAL}) in [
        (name, {k: v for k, v in data.items() if k in ("entity_id", "option")})
        for name, data in first
    ]
    assert not house.hub.battery.owned
    await house.minutes(60)
    assert house.sent()[before:] == first
    assert house.written() == done
