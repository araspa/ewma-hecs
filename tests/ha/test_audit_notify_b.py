# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the entities, the voice answers and the diagnostics say must be true."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.hecs import assist, const
from custom_components.hecs.core.hindsight import Hindsight
from custom_components.hecs.core.planner import Plan
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import FLAT, SOC, House, at, part
from .test_links import Pretend, direct, inverter  # noqa: F401
from .test_prices import LIVE, PRICE, remember
from .test_push import CAR, Mobile, chosen

# 2026-06-10 is a Wednesday. Thursday (3) has a habit of leaving at 06:00, and
# HECS is ready a quarter of an hour before it: 05:45.
HABIT = {"days": {"3": [360, 362, 365]}}


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def evening_with_a_car(hass: HomeAssistant, house: House, learn: bool) -> None:
    """18:50, a car at home, not plugged in, ready-by set to 07:00."""
    hass.states.async_set("switch.test_charger", "off")
    house.freezer.move_to(at("2026-06-10T18:50"))
    hass.states.async_set("sensor.test_plug", "disconnected")
    hass.states.async_set("sensor.test_soc", "60")
    hass.states.async_set("sensor.test_car_power", "0", {"unit_of_measurement": "kW"})
    hass.states.async_set("device_tracker.parked", "home")
    car = {**CAR, "tracker": "device_tracker.parked", "learn_ready": learn}
    await house.start(
        chosen("cars", plug_at="19:00"), [part("car", "car", "Test car", car)]
    )
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="smart"
    )
    house.hub.cars["car"].depart.load(HABIT)


@pytest.mark.parametrize(("learn", "told"), [(True, "05:45"), (False, "07:00")])
async def test_entities_05_voice_gives_the_time_the_plan_uses(
    hass: HomeAssistant, house: House, phone: Mobile, learn: bool, told: str
) -> None:
    """The voice answer gives the ready-by time that the plan works to."""
    await evening_with_a_car(hass, house, learn)
    assert assist.cars(house.hub)["cars"][0]["ready_by"] == told


@pytest.mark.parametrize(("learn", "told"), [(True, "05:45"), (False, "07:00")])
async def test_entities_05_reminder_gives_the_time_the_plan_uses(
    hass: HomeAssistant, house: House, phone: Mobile, learn: bool, told: str
) -> None:
    """The plug-in reminder gives the ready-by time that the plan works to."""
    await evening_with_a_car(hass, house, learn)
    await house.minutes(20)
    (reminder,) = phone.got
    assert reminder["message"].endswith(f"by {told}.")


async def test_entities_14_voice_money_says_which_money(
    hass: HomeAssistant, house: House
) -> None:
    """A price or cost told by voice says its currency."""
    await hass.config.async_update(currency="AUD")
    await house.start({"plan": FLAT})
    now = assist.right_now(house.hub)
    assert now["price_to_buy"] == 0.3
    assert now.get("price_unit") == "AUD/kWh"
    assert "AUD/kWh" in assist.spoken(now)
    cheap = assist.cheapest_hours(house.hub)
    assert cheap.get("price_unit") == "AUD/kWh"
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    house.hub.hindsight = [Hindsight(day, 4.2, 3.0, 5.0, 0.4, 0.2)]
    before = assist.yesterday(house.hub)
    assert before["paid_for_energy"] == 4.2
    assert before.get("currency") == "AUD"
