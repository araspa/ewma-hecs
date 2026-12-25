# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS does while Amber leaves something unsaid. Every value is made up."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.coordinator import NO_LIVE_SALE
from custom_components.hecs.price_feed import amber_demand_window

from .common import CHARGING, HOLDING, NORMAL, House
from .test_audit_amber_a import BUY, BUY_NOW, SELL, SELL_NOW
from .test_audit_amber_a import DEMAND as WINDOW
from .test_audit_amber_c import modes, night_charge
from .test_audit_cctl4_a_amber import amber_night, away, written
from .test_audit_cctl6_a import EVENING, amber_day, health
from .test_prices import DEMAND, PRICE, amber
from .test_storm_watch import WARNINGS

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


# ------------------------------ lead-297: a planned hold while nobody knows


async def live_hold(hass: HomeAssistant, house: House, sky: Any, window: str) -> None:
    """Amber's price is 0.10 now and 0.50 from 15:00, so HECS keeps the battery."""
    sky.peak, house.soc = 0, 50
    typed = {"base_rate": 0.10, "windows": [{**EVENING, "rate": 0.50}]}
    await amber_day(
        hass, house, "2026-06-10T09:00", 0.10, 0.0, typed, 0.50, storm=WARNINGS
    )
    hass.states.async_set(WINDOW, window)
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))


@pytest.mark.parametrize("silent", [True, False], ids=["silent", "control"])
async def test_lead_297_a_hold_ends_while_nobody_knows_the_window(
    hass: HomeAssistant, house: House, sky: Any, silent: bool
) -> None:
    """After 15 minutes without an answer the battery runs the house, once."""
    await live_hold(hass, house, sky, "off")
    await house.minutes(6)
    assert modes(house) == [HOLDING]
    if silent:
        away(hass, WINDOW)
    await house.tick(10, 120)
    assert house.hub.data.price == 0.10
    if not silent:
        assert modes(house) == [HOLDING]
        return
    assert modes(house) == [HOLDING, NORMAL]
    why = house.state("sensor", "why")
    assert "does not say whether the demand window is on" in why
    assert "battery runs the house" in why
    # Charging from the grid is off here, and the owner still hears of it.
    said = [text for text in health(house) if "demand window" in text]
    assert len(said) == 1
    assert "does not hold the battery" in said[0]


async def test_lead_297_no_hold_starts_while_nobody_knows(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The window was on when the sensor fell silent, so there is no order at all."""
    await live_hold(hass, house, sky, "on")
    await house.minutes(2)
    away(hass, WINDOW)
    await house.tick(15, 120)
    assert written(house) == []


@pytest.mark.parametrize("wish", ["storm", "goal", "event"])
async def test_lead_297_what_the_owner_asked_for_is_still_held(
    hass: HomeAssistant, house: House, sky: Any, wish: str
) -> None:
    """A storm reserve, a level by a time and a special price keep their hold."""
    hass.states.async_set(WARNINGS, "off")
    await live_hold(hass, house, sky, "on")
    await house.minutes(2)
    away(hass, WINDOW)
    await house.tick(10, 120)
    assert written(house) == []
    if wish == "storm":
        hass.states.async_set(WARNINGS, "on")
    elif wish == "goal":
        goal = house.entity("number", "battery_goal")
        await house.call("number.set_value", goal, value=50)
    else:
        await house.call("hecs.set_event", price=0.0, hours=1)
    await house.tick(8, 120)
    assert modes(house) == [HOLDING]


# ------------------------------------- lead-286: which price is the missing one


@pytest.mark.parametrize(
    ("gone", "missing"),
    [
        ((BUY, BUY_NOW), "There is no live price to buy"),
        pytest.param((SELL, SELL_NOW), NO_LIVE_SALE, id="control-sell"),
    ],
)
async def test_lead_286_the_reason_names_the_price_that_is_missing(
    hass: HomeAssistant, house: House, sky: Any, gone: tuple[str, ...], missing: str
) -> None:
    """What is sold has to be bought back, so either price can stop a sale."""
    sky.peak, house.soc = 100, 100
    await amber_night(hass, house, "2026-06-10T18:00", 0.30, 0.07)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    away(hass, *gone)
    await house.tick(15, 120)
    why = house.state("sensor", "why")
    assert missing in why
    assert ("There is no live price to sell" in why) == (SELL in gone)
    assert "HECS does not sell from the battery" in why
    assert written(house) == []
