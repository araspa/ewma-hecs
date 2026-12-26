# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of the charger's status words: written with spaces they mean the same."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings
from custom_components.hecs.devices import Car

from .test_cars import AMPS, CAR, LEVEL, PLUG, SWITCH


@pytest.mark.parametrize(
    ("word", "cable"),
    [
        ("not_connected", False),  # control
        ("Not connected", False),
        ("No vehicle", False),
        ("No car", False),  # control
        ("EV Disconnected", False),
        ("Connected", True),  # control
    ],
)
async def test_ev_11_the_same_word_with_spaces_means_no_cable(
    hass: HomeAssistant, word: str, cable: bool
) -> None:
    """A status written with spaces says the same as one with underscores."""
    hass.states.async_set(PLUG, word)
    assert readings.plugged(hass, PLUG) is cable


@pytest.mark.parametrize(
    ("word", "charging"),
    [
        ("ev_charging", True),  # control
        ("EV Charging", True),
        ("ev-charging", True),
        ("Not charging", False),  # control
        ("Paused", False),  # control
    ],
)
async def test_ev_11_a_car_that_says_it_is_charging_counts_as_charging(
    hass: HomeAssistant, word: str, charging: bool
) -> None:
    """Without a power meter the status text tells whether the car is charging."""
    # By hand: 10 A x 230 V x 1 phase = 2.3 kW while it charges, and 0 otherwise.
    car = Car(hass, "car", {**CAR, "power": None})
    hass.states.async_set(CAR["tracker"], "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(SWITCH, "on")
    hass.states.async_set(AMPS, "10")
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    assert readings.is_charging(hass, PLUG) is charging
    if word == "Not charging":
        return  # says nothing about the cable, so nothing about the power
    state = car.read(1000.0)
    assert state.charging is charging
    assert state.kw == pytest.approx(2.3 if charging else 0.0)
