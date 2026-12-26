# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The record of price forecasts is kept and shown, and decides nothing."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.hecs import support
from custom_components.hecs.core import price_record
from custom_components.hecs.core.price_record import SHOWN_AFTER, Side

from .common import FLAT, House, at, hours
from .test_prices import LIVE, PRICE

SENSOR = "price_forecast_error"


def publish(house: House, price: float, coming: float) -> None:
    """The price now, and what the coming two days are said to cost."""
    start = at("2026-06-10T00:00")
    # As a price service does it: the half hour under way carries the real price.
    real = dt_util.utcnow() + hours(0.5)
    rows = [
        {
            "start": (start + hours(i / 2)).isoformat(),
            "end": (start + hours((i + 1) / 2)).isoformat(),
            "price": price if start + hours(i / 2) <= real else coming,
        }
        for i in range(192)
    ]
    house.hass.states.async_set(PRICE, str(price), {"raw_today": rows})


async def begin(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T01:00:10"))
    publish(house, 0.20, 0.30)
    await house.start({"plan": LIVE})


async def half_hours(house: House, count: int, price: float, coming: float) -> None:
    for _ in range(count):
        publish(house, price, coming)
        await house.tick(10, 180)


def enable(house: House) -> str:
    registry = er.async_get(house.hass)
    entity = house.entity("sensor", SENSOR)
    registry.async_update_entity(entity, disabled_by=None)
    return entity


async def test_the_sensor_is_off_until_it_is_switched_on(house: House) -> None:
    await begin(house)
    entry = er.async_get(house.hass).async_get(house.entity("sensor", SENSOR))
    assert entry
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_a_fixed_plan_has_no_record(house: House) -> None:
    await house.start({"plan": FLAT})
    assert house.hub.price_record is None
    assert not er.async_get(house.hass).async_get_entity_id(
        "sensor",
        "hecs",
        f"{house.entry.entry_id}_{SENSOR}",  # type: ignore[union-attr]
    )
    assert "price_forecast_record" not in support.report(house.hub, "0")


async def test_the_record_is_shown_after_enough_half_hours(
    hass: HomeAssistant, house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    enough = 6  # the core test holds it to the real number
    monkeypatch.setattr(price_record, "SHOWN_AFTER", enough)
    await begin(house)
    await half_hours(house, 3, price=0.20, coming=0.30)
    assert house.hub.price_record
    assert house.hub.price_record.shown("buy", 1) is None
    await half_hours(house, 2 * enough, price=0.20, coming=0.30)  # 3 h is slower
    assert house.hub.price_record.shown("buy", 1) == pytest.approx(0.10, abs=0.01)
    report = support.report(house.hub, "0")["price_forecast_record"]
    assert set(report) == {"buy"}
    assert report["buy"]["1h"]["half_hours"] >= enough
    entry = house.entry
    assert entry
    enable(house)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    state = house.attributes("sensor", SENSOR)
    assert state["buy"]["1h"]["half_hours"] >= enough  # kept over the restart
    assert float(house.state("sensor", SENSOR)) == pytest.approx(
        state["buy"]["3h"]["typical_error"], abs=0.001
    )


async def test_a_price_that_is_away_is_not_compared(house: House) -> None:
    await begin(house)
    await half_hours(house, 6, price=0.20, coming=0.30)
    assert house.hub.price_record
    counted = house.hub.price_record.figures()["buy"]["1h"]["half_hours"]
    house.hass.states.async_set(PRICE, "unavailable")
    await house.tick(60, 180)
    after = house.hub.price_record.figures()["buy"]["1h"]["half_hours"]
    assert after <= counted + 1  # the half hour under way may still count


def decided(house: House) -> tuple[Any, ...]:
    hub = house.hub
    return (
        [(s.buy, s.sell) for s in hub.slots],
        [(s.action, round(s.soc, 3)) for s in hub.data.plan.slots],
        hub.data.action,
        hub.data.why,
        hub.data.price,
        hub.data.cheap,
        sorted(hub.bookings),
        house.written(),
    )


async def test_the_record_changes_no_decision(house: House) -> None:
    await begin(house)
    await house.control()
    await half_hours(house, 4, price=0.20, coming=0.30)
    record = house.hub.price_record
    assert record
    house.hub._replan = True
    await house.hub.async_refresh()  # the clock stands still for both plans
    before = decided(house)
    for side in record.sides.values():
        for error in side.errors.values():
            for _ in range(SHOWN_AFTER * 2):
                error.add(500.0)  # a forecast that is never anywhere near
    house.hub._replan = True
    await house.hub.async_refresh()
    assert record.shown("buy", 1) is not None
    assert decided(house) == before


async def test_watching_the_forecast_can_be_taken_away(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the record never fed, HECS plans the same."""
    monkeypatch.setattr(Side, "observe", lambda *_args: False)
    await begin(house)
    await house.control()
    await half_hours(house, 4, price=0.20, coming=0.30)
    assert house.hub.price_record
    assert house.hub.price_record.figures() == {}
    assert [s.buy for s in house.hub.slots[2:6]] == [0.30] * 4
    assert house.hub.data.price == 0.20


async def test_a_price_that_is_not_a_number_is_not_compared(house: House) -> None:
    await begin(house)
    await half_hours(house, 6, price=0.20, coming=0.30)
    assert house.hub.price_record
    counted = house.hub.price_record.figures()["buy"]["1h"]["half_hours"]
    house.hass.states.async_set(PRICE, "error")  # HECS keeps the old table
    await house.tick(40, 180)
    after = house.hub.price_record.figures()["buy"]["1h"]["half_hours"]
    assert after <= counted + 1
