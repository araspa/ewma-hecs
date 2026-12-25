# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chargers that say something new, answer late or not at all, and our own switch."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import readings
from custom_components.hecs.core.ev import CarCommand
from custom_components.hecs.core.loads import LoadCommand
from custom_components.hecs.devices import Car

from .common import House, at
from .test_audit_cctl_b import STOP, charge_now
from .test_audit_coord_learn import an_hour_of_charging
from .test_audit_ev2_a import LOGGER, broken
from .test_audit_ev_b import PLACE, Wallbox, cheap_night
from .test_cars import AMPS, CAR, LEVEL, PLUG, SWITCH, TRACKER, begin
from .test_loads import CLIMATE, PUMP, Air, add_pump, air, pump

ON = "input_boolean.turn_on"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ----------------------------------------------------------------------- lead-50


@pytest.mark.parametrize(
    "word",
    [
        "Charging",  # control: a word HECS knows, so the car's power is taken out
        "Charging (solar)",
    ],
)
async def test_lead_50_a_charge_under_an_unknown_word_is_not_house_use(
    hass: HomeAssistant, house: House, box: Wallbox, word: str
) -> None:
    """A status word HECS does not know is no proof that the car does not charge.

    The house used 0.5 kWh in the hour and the car 7.36. A new house assumes
    18 / 24 = 0.75, so anything over 1 means the car was learned as house use.
    It plays a whole hour, as HECS learns from nothing shorter, so it is slow.
    """

    def tell() -> None:
        hass.states.async_set(TRACKER, "home", force_update=True)
        hass.states.async_set(SWITCH, "on")
        hass.states.async_set(PLUG, word)

    hass.states.async_set(TRACKER, "home")
    kwh = await an_hour_of_charging(house, box, tell, tracker=TRACKER, power=None)
    assert kwh < 1.0


@pytest.mark.parametrize(
    ("word", "charging"),
    [
        ("Charging (solar)", None),
        ("Balancing", None),
        ("Charging", True),  # the rest are controls
        ("Paused", False),
        ("Not charging", False),
        ("Preparing", False),
        ("Available", False),
    ],
)
async def test_lead_50_only_a_known_word_says_whether_the_car_charges(
    hass: HomeAssistant, word: str, charging: bool | None
) -> None:
    """An unknown word is unknown. It confirms neither a charge nor a stop."""
    car = Car(hass, "car", {**CAR, "power": None, "switch": None, "current": None})
    hass.states.async_set(PLACE, "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    assert readings.is_charging(hass, PLUG) is charging
    car.read(1000.0)
    car.sent_at = 0.0  # a stop was sent before this status came in
    assert car._stop_confirmed() is (word in ("Paused", "Preparing"))
