# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The end of a battery test and the prices Amber does not give. All made up."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.coordinator import NO_AMBER_PRICE
from custom_components.hecs.guard import UNTESTED

from .common import CHARGING, FLAT, FRONIUS, GRID, HOLDING, NORMAL, SELLING, House, at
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
from .test_audit_cctl4_a_amber import away, silent_sensor, written
from .test_prices import DEMAND, LIVE, PRICE
from .test_selftest import modes, press

STORM = "binary_sensor.test_storm_warning"
FEED_IN = "sensor.test_feed_in"
EVENING = {"name": "Evening", "start": "15:00", "end": "22:00", "days": "all"}


def health(house: House) -> list[str]:
    """What the health sensor says is wrong. That no test was run does not count."""
    said = house.attributes("sensor", "health")["problems"]
    return [text for text in said if text != UNTESTED]


# ------------------------------------- lead-104: the end of the test itself


async def selling_test(hass: HomeAssistant, house: House, sky: Any) -> None:
    """The battery test sells, with control on and a plan that wants to charge."""
    sky.peak = 0
    house.load = 1.0
    hass.states.async_set(STORM, "on")
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "storm": STORM})
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.control()
    await house.minutes(10)
    await press(house, "test_control")
    for _ in range(30):
        await house.tick()
        if house.mode == SELLING:
            break
    assert house.mode == SELLING
    house.calls.clear()


async def no_grid_meter(hass: HomeAssistant, house: House, seconds: int) -> None:
    """The grid meter gives nothing for some time, one update every 30 seconds."""
    for _ in range(seconds // 30):
        house.freezer.tick(30)
        house.report(30)
        hass.states.async_set(GRID, "unavailable")
        await house.hub.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.data.why.startswith("Waiting for")


async def test_lead_104_the_sale_of_a_test_ends_after_a_short_outage(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A test that lost its meters gives the battery back at the next reading."""
    await selling_test(hass, house, sky)
    await no_grid_meter(hass, house, 30)
    await house.tick(2)
    assert modes(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_104_a_long_outage_gives_the_battery_back_once(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """After five minutes without meters it is given back, and not a second time."""
    await selling_test(hass, house, sky)
    await no_grid_meter(hass, house, 360)
    assert modes(house) == [NORMAL]
    await house.tick(2)
    assert modes(house).count(NORMAL) == 1


# ------------------------------------------ an Amber home with its own prices


async def amber_day(
    hass: HomeAssistant,
    house: House,
    when: str,
    buys: float,
    sells: float,
    typed: dict[str, Any],
    evening: float | None = None,
    **more: Any,
) -> None:
    """A battery on Amber's prices. `evening` is Amber's price from 15:00."""
    start = at(when)
    house.freezer.move_to(start + timedelta(seconds=30))
    until = round((at("2026-06-10T15:00") - start) / timedelta(minutes=30))
    later = buys if evening is None else evening
    amber_home(
        hass,
        rows(start, (6, 5, buys), (until - 1, 30, buys), (14, 30, later)),
        rows(start, (6, 5, sells), (until + 13, 30, sells)),
    )
    refresh(hass, start, buys, sells)
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": {**PLAN, **typed}, **more})
    await house.control()


def refresh(hass: HomeAssistant, now: datetime, buys: float, sells: float) -> None:
    """The two sensors with the price of this moment."""
    price_now(hass, BUY_NOW, row(now, 5, buys))
    price_now(hass, SELL_NOW, row(now, 5, sells))


# ---------------------------------------------- lead-252: bought for no sale


@pytest.mark.parametrize("gone", [True, False])
async def test_lead_252_nothing_is_bought_for_a_sale_that_is_refused(
    hass: HomeAssistant, house: House, sky: Any, gone: bool
) -> None:
    """A typed selling price of 2.00 is no reason to buy at Amber's 0.30.

    Without a live selling price HECS refuses every sale. One kWh bought and stored
    then only saves the same 0.30 later, less the loss of 10 %. So 0.27 comes back
    for 0.30 paid. The control has a live 2.00, and there HECS does buy.
    """
    sky.peak, house.soc = 100, 10
    sells = 0.0 if gone else 2.0
    await amber_day(hass, house, "2026-06-10T01:00", 0.30, sells, {"export_rate": 2.0})
    await house.minutes(2)
    assert written(house) == []
    if gone:
        away(hass, SELL, SELL_NOW)
        await house.tick(8, 120)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.tick(10, 120)
    assert house.hub.data.price == 0.30
    assert house.hub.data.sell == 2.0
    if gone:
        assert modes(house) == []
    else:
        assert modes(house)[0] == CHARGING


# ------------------------------------- lead-250: a demand sensor that is gone


async def test_lead_250_the_owner_hears_that_the_demand_sensor_is_silent(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """Health names the sensor, and disabling it brings the grid charge back."""
    await silent_sensor(hass, house, sky)
    assert house.written() == []
    said = [text for text in health(house) if "demand window" in text]
    assert len(said) == 1
    assert "amber demand" in said[0]
    assert "no planned charge from the grid" in said[0]
    er.async_get(hass).async_update_entity(
        DEMAND, disabled_by=er.RegistryEntryDisabler.USER
    )
    await house.minutes(2)
    assert health(house) == []
    assert modes(house) == [CHARGING]


async def test_lead_250_a_sensor_that_answers_is_no_problem(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """For 15 minutes the last answer counts, and nothing is wrong yet."""
    await silent_sensor(hass, house, sky)
    hass.states.async_set(DEMAND, "off")
    await house.tick()
    hass.states.async_set(DEMAND, "unavailable")
    await house.minutes(10)
    assert health(house) == []


# --------------------------------------------- lead-251: only the sale unknown


async def test_lead_251_health_says_that_the_selling_price_is_missing(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """Amber gives a price to buy and none to sell: the owner is told after 15 min."""
    sky.peak, house.soc = 100, 50
    await amber_day(hass, house, "2026-06-10T01:00", 0.30, 0.05, {})
    await house.minutes(2)
    away(hass, SELL, SELL_NOW)
    await house.tick(5, 120)
    assert health(house) == []
    await house.tick(5, 120)
    assert health(house) == [
        "There is no live price to sell, so the fallback is used and HECS does not "
        "sell from the battery"
    ]
    refresh(hass, at("2026-06-10T01:22"), 0.30, 0.05)
    await house.tick()
    assert health(house) == []


async def test_lead_251_a_plain_selling_price_waits_as_the_buying_price_does(
    hass: HomeAssistant, house: House
) -> None:
    """Any other price sensor counts to the end of its half hour, then it is told."""
    house.freezer.move_to(at("2026-06-10T10:00"))
    hass.states.async_set(PRICE, "0.30")
    hass.states.async_set(FEED_IN, "0.05")
    await house.start({"plan": {**LIVE, "live_export": FEED_IN}})
    await house.minutes(2)
    hass.states.async_set(FEED_IN, "unavailable")
    await house.minutes(10)
    assert health(house) == []
    await house.minutes(20)
    assert health(house) == ["There is no live price to sell, so the fallback is used"]


# -------------------------------------------- lead-253: a hold for a typed price


async def typed_hold(
    hass: HomeAssistant, house: House, sky: Any, *, gone: bool, **more: Any
) -> None:
    """The typed plan is 0.10 now and 0.50 from 15:00, so it would hold the battery."""
    sky.peak, house.soc = 0, 50
    typed = {"base_rate": 0.10, "windows": [{**EVENING, "rate": 0.50}]}
    now, evening = (0.50, 0.10) if gone else (0.10, 0.50)
    hass.states.async_set(STORM, "off")
    await amber_day(
        hass, house, "2026-06-10T09:00", now, 0.0, typed, evening, storm=STORM, **more
    )
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))
    await house.minutes(2)
    if gone:
        assert modes(house) == []
        away(hass, BUY, SELL, BUY_NOW, SELL_NOW)


async def test_lead_253_no_hold_for_a_typed_price(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """In an outage the battery runs the house, whatever the typed prices say."""
    await typed_hold(hass, house, sky, gone=True)
    await house.tick(15, 120)
    assert house.hub.data.price == 0.10
    assert written(house) == []
    assert house.state("sensor", "why") == NO_AMBER_PRICE


async def test_lead_253_a_hold_for_live_prices_stays(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The same two prices from Amber itself are a good reason to hold."""
    await typed_hold(hass, house, sky, gone=False)
    await house.tick(5, 120)
    assert modes(house) == [HOLDING]


async def test_lead_253_the_reserve_for_a_storm_is_still_held(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A storm keeps the battery at 80 %, with or without a price."""
    await typed_hold(hass, house, sky, gone=True)
    hass.states.async_set(STORM, "on")
    await house.tick(12, 120)
    assert modes(house) == [HOLDING]
    assert house.mode == HOLDING


async def test_lead_253_a_battery_goal_is_still_held(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The owner asked for a level by a time, so what is stored for it stays."""
    await typed_hold(hass, house, sky, gone=True)
    await house.call(
        "number.set_value", house.entity("number", "battery_goal"), value=50
    )
    await house.tick(15, 120)
    assert modes(house) == [HOLDING]
