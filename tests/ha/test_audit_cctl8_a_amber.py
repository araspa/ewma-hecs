# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS does while Amber leaves something unsaid. Every value is made up."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.price_feed import amber_demand_window

from .common import CHARGING, NORMAL, House
from .test_audit_amber_c import modes, night_charge
from .test_audit_cctl6_a import health
from .test_prices import DEMAND, PRICE, amber

# ------------------------- lead-296: a demand sensor that never gave an answer


def shows(hass: HomeAssistant, entity_id: str, word: str | None) -> None:
    """The sensor shows this, or has no state at all."""
    if word is None:
        hass.states.async_remove(entity_id)
    else:
        hass.states.async_set(entity_id, word)


@pytest.mark.parametrize("silent", ["unavailable", None])
async def test_lead_296_a_sensor_silent_since_the_start_is_unknown(
    hass: HomeAssistant, house: House, sky: Any, silent: str | None
) -> None:
    """After a restart a silent sensor is no "no": 15 minutes later the charge ends."""
    amber(hass)
    shows(hass, DEMAND, silent)
    await night_charge(hass, house, sky)
    # The sensor gets the same 15 minutes as one that stopped answering.
    await house.minutes(2)
    assert modes(house) == [CHARGING]
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is None
    assert modes(house) == [CHARGING, NORMAL]
    said = [text for text in health(house) if "demand window" in text]
    assert len(said) == 1
    # Without a state there is no name to show, only the id.
    assert "amber demand" in said[0].replace("_", " ")
    # An answer rules at once.
    shows(hass, DEMAND, "off")
    await house.minutes(6)
    assert modes(house) == [CHARGING, NORMAL, CHARGING]
    assert health(house) == []


@pytest.mark.parametrize("before", [True, False], ids=["loaded-late", "loaded"])
async def test_lead_296_a_plan_without_a_window_keeps_charging(
    hass: HomeAssistant, house: House, sky: Any, before: bool
) -> None:
    """Amber's sensor shows "unknown" when the plan has no demand window.

    That stays so when the sensor goes away later, and also when it came late.
    """
    amber(hass)
    shows(hass, DEMAND, "unavailable" if before else "unknown")
    await night_charge(hass, house, sky)
    await house.minutes(2)
    shows(hass, DEMAND, "unknown")
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is False
    shows(hass, DEMAND, "unavailable")
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is False
    assert modes(house) == [CHARGING]
    # Amber says yes after all: from now on the sensor counts like any other.
    shows(hass, DEMAND, "on")
    await house.tick()
    assert amber_demand_window(hass, PRICE) is True
    shows(hass, DEMAND, "unknown")
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is None
