# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Amber stops giving prices: an old forecast is not the price for ever.

Every value here is made up. Amber's action answers from memory, so it goes on
giving the same old rows while Amber's own sensors are away.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.prices import amber_price_missing

from .common import House, at
from .test_amber_price_shapes import (
    BASE,
    BUY,
    BUY_NOW,
    PLAN,
    SELL,
    SELL_NOW,
    SOLD,
    amber_home,
    buy,
    price_now,
    row,
    rows,
    sell,
)
from .test_prices import owned

BEGIN = "2026-06-10T01:00"  # a time zone is only known inside a test
NO_PRICE = "There is no live price, so the fallback is used"


def prices(cost: float, earn: float) -> tuple[list[Any], list[Any]]:
    """Five minutes at a time to 01:30, and then half hours, all at one price."""
    first = at(BEGIN) + timedelta(minutes=5)
    return (
        rows(first, (5, 5, cost), (40, 30, cost)),
        rows(first, (5, 5, earn), (40, 30, earn)),
    )


def away(hass: HomeAssistant, *sensors: str) -> None:
    """These sensors, or all four, stop giving a price."""
    for entity_id in sensors or (BUY, SELL, BUY_NOW, SELL_NOW):
        hass.states.async_set(entity_id, "unavailable")


async def amber_at_work(
    hass: HomeAssistant, house: House, *, action: bool = True
) -> tuple[list[Any], list[Any]]:
    """A house with Amber's prices, seen for the last time at 01:02."""
    buying, selling = prices(0.12, 0.03)
    amber_home(hass, buying, selling, action=action)
    price_now(hass, BUY_NOW, row(at(BEGIN), 5, 0.12))
    price_now(hass, SELL_NOW, row(at(BEGIN), 5, 0.03))
    await house.start({"plan": PLAN})
    await house.minutes(2)
    assert house.hub.data.price == 0.12
    assert house.hub.data.sell == 0.03
    return buying, selling


async def watch(house: House, ticks: int, seconds: int = 30) -> set[tuple[Any, ...]]:
    """Every (price, price at 04:00, price problem) that these updates show."""
    seen = set()
    for _ in range(ticks):
        await house.tick(seconds=seconds)
        data = house.hub.data
        coming = buy(house, at("2026-06-10T04:00"))
        seen.add((data.price, coming, data.problems.get("price")))
    return seen


@pytest.mark.parametrize("action", ["answers", "refuses", "missing"])
async def test_amber_m1_old_prices_are_dropped_after_15_minutes(
    hass: HomeAssistant, house: House, action: str
) -> None:
    """An outage of 15 minutes ends the old prices, and HECS says so."""
    await amber_at_work(hass, house, action=action != "missing")

    async def refuse(call: ServiceCall) -> dict[str, Any]:
        raise ServiceValidationError("Not loaded")

    if action == "refuses":
        hass.services.async_register(
            "amberelectric",
            "get_forecasts",
            refuse,
            supports_response=SupportsResponse.ONLY,
        )
    away(hass)
    # To 01:16:30, which is 14 and a half minutes after the last price.
    assert await watch(house, 6, 145) == {(0.12, 0.12, None)}
    if action != "missing":  # the kept selling prices come from the action
        assert house.hub.data.sell == 0.03
        assert sell(house, at("2026-06-10T04:00")) == 0.03
    # At 01:17 it is 15 minutes, and it stays so to 01:37.
    assert await watch(house, 1) == {(BASE, BASE, NO_PRICE)}
    assert await watch(house, 5, 240) == {(BASE, BASE, NO_PRICE)}
    assert house.hub.data.sell == SOLD
    assert sell(house, at("2026-06-10T04:00")) == SOLD
    assert house.hub.tariff.dynamic_import == []
    assert house.hub.tariff.dynamic_export == []
    assert {s.buy for s in house.hub.slots} == {BASE}
    assert house.state("binary_sensor", "problem") == "on"
    asked = "amberelectric.get_forecasts"  # it only reads
    assert [call for call in house.written() if call[0] != asked] == []


async def test_amber_m1_new_prices_are_used_as_soon_as_they_are_back(
    hass: HomeAssistant, house: House
) -> None:
    """After an outage the first update has the new prices and none of the old."""
    buying, selling = await amber_at_work(hass, house)
    away(hass)
    await house.tick(4, 420)  # to 01:30
    assert house.hub.data.price == BASE
    buying[:], selling[:] = prices(0.45, -0.02)
    # Amber's list starts with the interval after this one.
    del buying[:6], selling[:6]
    half = at(BEGIN) + timedelta(minutes=30)
    for entity_id, one in ((BUY, buying[0]), (SELL, selling[0])):
        hass.states.async_set(entity_id, str(one["per_kwh"]))
    price_now(hass, BUY_NOW, row(half, 30, 0.44, late=0))
    price_now(hass, SELL_NOW, row(half, 30, -0.01, late=0))
    assert await watch(house, 1) == {(0.44, 0.45, None)}
    assert house.hub.data.sell == -0.01
    assert sell(house, at("2026-06-10T04:00")) == -0.02


async def test_amber_m1_a_short_gap_starts_the_15_minutes_again(
    hass: HomeAssistant, house: House
) -> None:
    """Two gaps of 10 minutes with a price in between drop nothing."""
    await amber_at_work(hass, house)
    away(hass)
    assert await watch(house, 4, 150) == {(0.12, 0.12, None)}
    price_now(hass, BUY_NOW, row(at(BEGIN) + timedelta(minutes=10), 5, 0.12))
    price_now(hass, SELL_NOW, row(at(BEGIN) + timedelta(minutes=10), 5, 0.03))
    assert await watch(house, 1) == {(0.12, 0.12, None)}
    away(hass)
    assert await watch(house, 4, 150) == {(0.12, 0.12, None)}
    assert house.hub.data.sell == 0.03


@pytest.mark.parametrize("gone", [(BUY, SELL), (BUY_NOW, SELL_NOW)])
async def test_amber_m1_one_working_price_sensor_is_enough(
    hass: HomeAssistant, house: House, gone: tuple[str, str]
) -> None:
    """While one of Amber's two price sensors gives a price, the prices stay."""
    await amber_at_work(hass, house)
    away(hass, *gone)
    assert await watch(house, 5, 300) == {(0.12, 0.12, None)}
    assert house.hub.data.sell == 0.03


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(10, (0.12, 0.12, None)), (20, (BASE, BASE, NO_PRICE))],
)
async def test_amber_m1_a_restart_does_not_bring_old_prices_back(
    hass: HomeAssistant,
    house: House,
    minutes: int,
    expected: tuple[Any, ...],
) -> None:
    """HECS restarts in an outage: Amber's sensors tell since when it lasts."""
    await amber_at_work(hass, house)
    away(hass)
    await house.tick(4, minutes * 15)
    assert house.entry is not None
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await watch(house, 1) == {expected}


@pytest.mark.parametrize("source", ["own list", "nordpool"])
async def test_amber_m1_other_live_prices_are_kept_as_before(
    hass: HomeAssistant, house: House, source: str
) -> None:
    """Day-ahead prices of others are final, so they stay while the sensor is away."""
    mine = "sensor.my_own_prices"
    listed = [
        row(at(BEGIN) + timedelta(minutes=30 * i), 30, 0.12 + 0.01 * (i % 2), late=0)
        for i in range(8)
    ]
    if source == "nordpool":
        owned(hass, "nordpool", "SE3-current_price")
        mine = "sensor.test_price"

        async def answer(call: ServiceCall) -> dict[str, Any]:
            found = listed if call.data["date"] == "2026-06-09" else []
            return {
                "SE3": [
                    {
                        "start": one["start_time"],
                        "end": one["end_time"],
                        "price": one["per_kwh"] * 1000,
                    }
                    for one in found
                ]
            }

        hass.services.async_register(
            "nordpool",
            "get_prices_for_date",
            answer,
            supports_response=SupportsResponse.ONLY,
        )
        hass.states.async_set(mine, "0.12")
    else:
        hass.states.async_set(mine, "0.12", {"forecasts": listed})
    entry = er.async_get(hass).async_get(mine)
    assert entry is None or entry.platform != "amberelectric"
    plan = {**PLAN, "live_import": mine, "live_export": None}
    await house.start({"plan": plan})
    before = list(house.hub.tariff.dynamic_import)
    assert len(before) == 8
    away(hass, mine)
    await house.tick(4, 600)  # to 01:40, in the second row
    assert house.hub.tariff.dynamic_import == before
    assert house.hub.data.price == pytest.approx(0.13)
    assert "price" not in house.hub.data.problems


# ------------------------------------------- the question the battery has to ask


def missing(house: House, plan: dict[str, Any], when: str) -> tuple[bool, bool]:
    """Whether the live price is missing for a purchase and for a sale."""
    hub = house.hub
    moment = at(when)
    return (
        amber_price_missing(hub.hass, plan, hub.tariff, moment),
        amber_price_missing(hub.hass, plan, hub.tariff, moment, selling=True),
    )


async def test_amber_m1_a_missing_live_price_can_be_asked_for(
    hass: HomeAssistant, house: House
) -> None:
    """In an outage both answers turn to yes after 15 minutes, and back again."""
    await amber_at_work(hass, house)
    now = "2026-06-10T01:20"
    assert missing(house, PLAN, now) == (False, False)
    away(hass)
    await house.tick(2, 420)
    assert missing(house, PLAN, now) == (False, False)
    await house.tick(seconds=120)
    assert missing(house, PLAN, now) == (True, True)
    # A special price for this hour is a known price to buy at, not to sell at.
    tariff = house.hub.tariff
    tariff.events = [(at(BEGIN), at("2026-06-10T02:00"), 0.0)]
    assert missing(house, PLAN, now) == (False, True)
    tariff.events = []
    price_now(hass, BUY_NOW, row(at("2026-06-10T01:15"), 5, 0.12))
    await house.tick()
    assert missing(house, PLAN, now) == (False, True)  # selling is still away
    price_now(hass, SELL_NOW, row(at("2026-06-10T01:15"), 5, 0.03))
    await house.tick()
    assert missing(house, PLAN, now) == (False, False)


@pytest.mark.parametrize("kind", ["live", "flat"])
async def test_amber_m1_a_home_without_amber_never_misses_its_price(
    hass: HomeAssistant, house: House, kind: str
) -> None:
    """A sensor of somebody else, or no live plan, changes nothing."""
    mine = "sensor.my_own_prices"
    away(hass, mine)
    plan = {**PLAN, "plan_type": kind, "live_import": mine, "live_export": mine}
    await house.start({"plan": plan})
    await house.minutes(1)
    assert house.hub.data.price == BASE
    assert missing(house, plan, BEGIN) == (False, False)
