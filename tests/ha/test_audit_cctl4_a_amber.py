# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery of an Amber home while Amber does not answer. Every value is made up."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.coordinator import (
    DEMAND_UNKNOWN,
    DEMAND_WINDOW,
    NO_AMBER_PRICE,
    NO_LIVE_SALE,
)

from .common import CHARGING, FRONIUS, HOLDING, NORMAL, SELLING, TOU, House, at
from .test_audit_amber_a import (
    BUY,
    BUY_NOW,
    PLAN,
    SELL,
    SELL_NOW,
    amber_home,
    price_now,
    row,
    rows,
)
from .test_audit_amber_c import modes, night_charge
from .test_prices import DEMAND, amber

STORM = "binary_sensor.test_storm"
FORECAST = "amberelectric.get_forecasts"  # it only reads


def written(house: House) -> list[tuple[str, dict[str, Any]]]:
    """Every call that could change the house."""
    return [call for call in house.written() if call[0] != FORECAST]


# ------------------------------------------------ lead-123: the demand window


async def silent_sensor(
    hass: HomeAssistant, house: House, sky: Any, last: str = "on"
) -> None:
    """The demand window sensor gave this answer, and then none for 20 minutes."""
    amber(hass)
    hass.states.async_set(DEMAND, last)
    await night_charge(hass, house, sky)
    await house.minutes(2)
    hass.states.async_set(DEMAND, "unavailable")
    await house.tick(4, 300)


async def test_lead_123_no_charge_while_nobody_knows_the_window(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """After 15 minutes without an answer HECS starts no planned grid charge."""
    await silent_sensor(hass, house, sky)
    await house.minutes(10)
    assert house.written() == []
    assert house.mode == NORMAL
    assert house.state("sensor", "why") == DEMAND_UNKNOWN
    # The sensor is back and says no: the charge starts, and its answer rules again.
    hass.states.async_set(DEMAND, "off")
    await house.minutes(2)
    assert modes(house) == [CHARGING]
    hass.states.async_set(DEMAND, "on")
    await house.minutes(2)
    assert modes(house) == [CHARGING, NORMAL]
    assert house.state("sensor", "why") == DEMAND_WINDOW


async def test_lead_123_a_charge_ends_when_the_sensor_stays_away(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A last answer of no counts for 15 minutes. Then the charge stops, once."""
    await silent_sensor(hass, house, sky, "off")
    await house.minutes(5)
    assert modes(house) == [CHARGING, NORMAL]
    assert house.state("sensor", "why") == DEMAND_UNKNOWN


async def test_lead_123_the_owners_own_charge_goes_on(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A charge that a person asked for runs, whatever the sensor says."""
    await silent_sensor(hass, house, sky)
    assert house.written() == []
    await house.call("hecs.charge_battery", hours=1, power=3, target=80)
    await house.minutes(2)
    assert modes(house) == [CHARGING]
    assert house.state("sensor", "why") == "Because you asked"


async def test_lead_123_an_event_of_the_owner_goes_on(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The owner gave this hour a special price, so HECS still charges in it."""
    await silent_sensor(hass, house, sky)
    assert house.written() == []
    await house.call("hecs.set_event", price=0.0, hours=1)
    await house.minutes(6)
    assert modes(house) == [CHARGING]


# --------------------------------------------- lead-122: no live price at all


async def amber_night(
    hass: HomeAssistant, house: House, when: str, buys: float, sells: float, **more: Any
) -> None:
    """A home with a battery and Amber's prices. Its typed plan is cheap at night."""
    start = at(when)
    house.freezer.move_to(start)
    amber_home(
        hass,
        rows(start, (6, 5, buys), (40, 30, buys)),
        rows(start, (6, 5, sells), (40, 30, sells)),
    )
    price_now(hass, BUY_NOW, row(start, 5, buys))
    price_now(hass, SELL_NOW, row(start, 5, sells))
    await house.add_inverter()
    typed = {**PLAN, "windows": TOU["windows"], **more.pop("typed", {})}
    await house.start({**FRONIUS, "plan": typed, **more})
    await house.control()
    await house.minutes(6)
    assert written(house) == []


def away(hass: HomeAssistant, *sensors: str) -> None:
    """These sensors of Amber stop giving a price."""
    for entity_id in sensors:
        hass.states.async_set(entity_id, "unavailable")


async def test_lead_122_no_charge_at_a_typed_price(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """In an outage the typed night price of 0.08 is no reason to buy.

    Amber's own price was 0.30 all night. The typed plan has 0.60 from 15:00, so
    HECS would fill the battery now.
    """
    sky.peak, house.soc = 100, 10
    await amber_night(hass, house, "2026-06-10T01:00", 0.30, 0.03)
    away(hass, BUY, SELL, BUY_NOW, SELL_NOW)
    said = set()
    for _ in range(100):  # until 04:30
        await house.tick(1, 120)
        said.add(house.state("sensor", "why"))
    assert house.hub.data.price == 0.08
    assert written(house) == []
    assert NO_AMBER_PRICE in said


async def test_lead_122_a_storm_and_the_owner_still_fill_the_battery(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The storm reserve is filled without a live price, and a request is obeyed."""
    sky.peak, house.soc = 100, 10
    hass.states.async_set(STORM, "off")
    await amber_night(hass, house, "2026-06-10T01:00", 0.30, 0.03, storm=STORM)
    away(hass, BUY, SELL, BUY_NOW, SELL_NOW)
    await house.tick(10, 120)
    assert written(house) == []
    hass.states.async_set(STORM, "on")
    await house.minutes(12)
    assert modes(house) == [HOLDING, CHARGING]
    # The reserve is 80 %. From there it is the plan's own wish again.
    await house.tick(60, 120)
    assert 78 <= house.soc <= 83
    assert house.mode != CHARGING
    before = len(modes(house))
    await house.call("hecs.charge_battery", hours=1, power=3, target=95)
    await house.minutes(2)
    assert modes(house)[before:] == [CHARGING]


@pytest.mark.parametrize("gone", [False, True])
async def test_lead_122_no_sale_at_a_typed_price(
    hass: HomeAssistant, house: House, sky: Any, gone: bool
) -> None:
    """Without a live selling price HECS sells nothing at the typed 2.00.

    The control has Amber's price of 2.00, and there HECS sells.
    """
    sky.peak, house.soc = 100, 100
    live = 0.0 if gone else 2.0
    start = "2026-06-10T18:00"
    typed = {"export_rate": 2.0}
    await amber_night(hass, house, start, 0.30, live, typed=typed)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    if gone:
        away(hass, SELL, SELL_NOW)
        await house.tick(15, 120)
        assert house.hub.data.sell == 2.0
        # Amber still gives the price to buy, so only the sale is stopped.
        assert SELLING not in modes(house)
        assert house.state("sensor", "why").endswith(NO_LIVE_SALE)
    else:
        await house.minutes(10)
        assert modes(house) == [SELLING]
