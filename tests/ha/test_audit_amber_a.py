# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Amber prices in the shape Amber sends them: starts at second 1, and odd values.

Every value here is made up. Only the shape is Amber's: a row ends on the minute and
the next one starts one second later, near rows last 5 minutes and later ones 30.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import PUSH_NEGATIVE_PRICE

from .common import House, at
from .test_push import Mobile, chosen
from .test_push_wiring import told

SITE = "01MADEUPSITE"
BUY = "sensor.amber_general_forecast"
SELL = "sensor.amber_feed_in_forecast"
BUY_NOW = "sensor.amber_general_price"
SELL_NOW = "sensor.amber_feed_in_price"
DEMAND = "binary_sensor.amber_demand_window"

BASE = 0.30  # the typed prices, for when nobody knows the real one
SOLD = 0.07
PLAN: dict[str, Any] = {
    "plan_type": "live",
    "plan_name": "Amber",
    "base_rate": BASE,
    "export_rate": SOLD,
    "supply": 1.0,
    "windows": [],
    "live_import": BUY,
    "live_export": SELL,
}
SECOND = timedelta(seconds=1)


def row(
    start: datetime, minutes: int, price: Any, late: int = 1, **more: Any
) -> dict[str, Any]:
    """One price from Amber. It starts `late` seconds after the minute."""
    begin = start.astimezone(UTC)
    return {
        "duration": minutes,
        "date": start.date().isoformat(),
        "start_time": (begin + timedelta(seconds=late)).isoformat(),
        "end_time": (begin + timedelta(minutes=minutes)).isoformat(),
        "per_kwh": price,
        "spot_per_kwh": 0.0312,
        "renewables": 41,
        "spike_status": "none",
        "descriptor": "neutral",
        "estimate": False,
        **more,
    }


def rows(start: datetime, *runs: tuple[int, int, Any]) -> list[dict[str, Any]]:
    """Rows one after the other: (how many, minutes each, price). None leaves a gap."""
    found = []
    for count, minutes, price in runs:
        for _ in range(count):
            if price is not None:
                found.append(row(start, minutes, price))
            start += timedelta(minutes=minutes)
    return found


def amber_home(
    hass: HomeAssistant,
    buying: list[dict[str, Any]],
    selling: list[dict[str, Any]] | None = None,
    *,
    action: bool = True,
) -> None:
    """Amber's integration with the sensors of one site, and its forecast action."""
    entry = MockConfigEntry(domain="amberelectric", title="Amber")
    entry.add_to_hass(hass)
    for entity_id, unique_id in (
        (BUY, "forecasts-general"),
        (SELL, "forecasts-feed_in"),
        (BUY_NOW, "current-general"),
        (SELL_NOW, "current-feed_in"),
        (DEMAND, "demand_window"),
    ):
        domain, _, name = entity_id.partition(".")
        made = er.async_get(hass).async_get_or_create(
            domain,
            "amberelectric",
            f"{SITE}-{unique_id}",
            suggested_object_id=name,
            config_entry=entry,
        )
        assert made.entity_id == entity_id
    # What Amber's integration shows for a plan without a demand window.
    hass.states.async_set(DEMAND, "unknown")
    lists = {"general": buying, "feed_in": selling or []}
    for entity_id, listed in ((BUY, buying), (SELL, selling or [])):
        if listed:
            hass.states.async_set(
                entity_id, str(listed[0]["per_kwh"]), {"forecasts": listed}
            )

    async def answer(call: ServiceCall) -> dict[str, Any]:
        return {"forecasts": lists[call.data["channel_type"]]}

    if action:
        hass.services.async_register(
            "amberelectric",
            "get_forecasts",
            answer,
            supports_response=SupportsResponse.ONLY,
        )


def price_now(hass: HomeAssistant, entity_id: str, one: dict[str, Any]) -> None:
    """The sensor with the price of the interval now."""
    hass.states.async_set(entity_id, str(one["per_kwh"]), one)


def buy(house: House, when: datetime) -> float:
    """What HECS takes one kWh to cost at a moment."""
    return house.hub.tariff.import_rate(when)


def sell(house: House, when: datetime) -> float:
    """What HECS takes one sold kWh to earn at a moment."""
    return house.hub.tariff.export_price(when)


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


# ------------------------------------------------ one second between two rows


async def test_lead_122_every_second_has_ambers_price(
    hass: HomeAssistant, house: House
) -> None:
    """A moment between two rows that follow each other has Amber's price."""
    start = at("2026-06-10T01:00")
    five, half_past = start + timedelta(minutes=5), at("2026-06-10T01:30")
    # 01:00 to 01:30 at 0.12 in 5-minute rows, then half hours at 0.45.
    coming = rows(five, (5, 5, 0.12), (4, 30, 0.45))
    sold = rows(five, (5, 5, 0.03), (4, 30, -0.02))
    amber_home(hass, coming, sold)
    price_now(hass, BUY_NOW, row(start, 5, 0.12))
    price_now(hass, SELL_NOW, row(start, 5, 0.03))
    house.freezer.move_to(start + timedelta(minutes=4, seconds=30))
    await house.start({"plan": PLAN})
    assert buy(house, five + SECOND) == 0.12  # the control: inside a row
    assert sell(house, five + SECOND) == 0.03
    assert buy(house, five) == 0.12
    assert sell(house, five) == 0.03
    assert buy(house, half_past) == 0.45
    assert sell(house, half_past) == -0.02
    # 0.12 lasts from now to 01:30, so nothing changes at 01:05.
    assert house.hub.tariff.next_change(five - 30 * SECOND) == half_past
    # The half hour from 01:30 costs 0.45 all the way through, to the last second.
    until = half_past + timedelta(minutes=30)
    assert house.hub.tariff.import_over(half_past, until) == pytest.approx(
        0.45, abs=1e-9
    )
    # An update on the boundary itself shows Amber's price, and no price problem.
    await house.tick()
    assert house.hub.data.price == 0.12
    assert house.hub.data.sell == 0.03
    assert "price" not in house.hub.data.problems


async def test_lead_122_without_the_action_too(
    hass: HomeAssistant, house: House
) -> None:
    """The list on Amber's own sensor has the same seconds, and gets the same care."""
    start = at("2026-06-10T01:00")
    coming = rows(start + timedelta(minutes=5), (5, 5, 0.12), (4, 30, 0.45))
    amber_home(hass, coming, action=False)
    # The sensor shows 0.18 now, and its list starts at 01:05.
    hass.states.async_set(BUY, "0.18", {"forecasts": coming})
    await house.start({"plan": PLAN})
    here = start + timedelta(minutes=2)
    assert buy(house, here) == 0.18
    assert buy(house, start + timedelta(minutes=10)) == 0.12
    assert house.hub.tariff.next_change(here) == start + timedelta(minutes=5)
    assert house.hub.tariff.next_change(
        start + timedelta(minutes=5)
    ) == start + timedelta(minutes=30)


async def test_lead_122_the_message_below_zero_names_the_end(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """The message says when power costs something again, over many equal rows."""
    noon = at("2026-06-10T12:00")
    coming = rows(noon, (6, 5, -0.05), (1, 30, -0.02), (4, 30, 0.10))
    house.freezer.move_to(noon + timedelta(minutes=2, seconds=10))
    amber_home(hass, coming)
    await house.start({"plan": PLAN, **chosen("money")})
    await house.minutes(2)
    (below,) = told(phone, PUSH_NEGATIVE_PRICE)
    # -0.05 to 12:30 and -0.02 to 13:00. The first price above zero starts there.
    assert below["message"] == (
        "Buying power costs -$0.05 per kWh until 13:00. A good time to run big things."
    )


async def test_lead_122_the_cheap_power_message_names_the_end(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """The message says when power stops being cheap, not when the next row starts."""
    begin = at("2026-06-09T23:30")
    # Dear to midnight, cheap to 06:00, and dear for the rest of the day.
    coming = rows(begin, (1, 30, 0.40), (12, 30, 0.10), (40, 30, 0.40))
    house.freezer.move_to(at("2026-06-09T23:50"))
    amber_home(hass, coming)
    await house.start({"plan": PLAN, **chosen("money")})
    await house.minutes(25)
    (cheap,) = told(phone, "cheap_start")
    assert cheap["message"] == (
        "Power is cheap now: $0.10 per kWh until 06:00. A good time for big jobs."
    )


@pytest.mark.parametrize(
    ("late", "known"),
    [(0, True), (1, True), (2, True), (3, False), (300, False)],
)
async def test_lead_122_only_two_seconds_are_joined(
    hass: HomeAssistant, house: House, late: int, known: bool
) -> None:
    """A hole of more than two seconds is a price nobody gave, so it stays unknown."""
    start = at("2026-06-10T01:00")
    edge = start + timedelta(minutes=10)
    coming = [row(start, 10, 0.12), row(edge, 30, 0.12, late)]
    amber_home(hass, coming)
    await house.start({"plan": PLAN})
    tariff = house.hub.tariff
    assert tariff.is_known(edge - SECOND)
    assert tariff.is_known(edge) is known
    assert buy(house, edge) == (0.12 if known else BASE)
    assert tariff.is_known(edge + late * SECOND)


async def test_lead_122_a_missing_row_stays_unknown(
    hass: HomeAssistant, house: House
) -> None:
    """Five minutes Amber left out are not filled with the price before or after."""
    start = at("2026-06-10T01:00")
    gap = start + timedelta(minutes=10)
    amber_home(hass, rows(start, (2, 5, 0.12), (1, 5, None), (3, 5, 0.12)))
    await house.start({"plan": PLAN})
    tariff = house.hub.tariff
    assert tariff.next_change(start + timedelta(minutes=1)) == gap
    assert [tariff.is_known(gap + timedelta(minutes=m)) for m in (-1, 0, 4, 6)] == [
        True,
        False,
        False,
        True,
    ]
    assert buy(house, gap + timedelta(minutes=4)) == BASE


async def test_lead_122_other_price_sensors_stay_as_they_are(
    hass: HomeAssistant, house: House
) -> None:
    """The same rows from a sensor that is not Amber's are used exactly as given."""
    start = at("2026-06-10T01:00")
    five = start + timedelta(minutes=5)
    listed = rows(start, (2, 5, 0.12))
    mine = "sensor.my_own_prices"
    hass.states.async_set(mine, "0.12", {"forecasts": listed})
    house.freezer.move_to(start + timedelta(minutes=1))
    await house.start({"plan": {**PLAN, "live_import": mine, "live_export": mine}})
    expected = [
        (start + SECOND, five, 0.12),
        (five + SECOND, five + timedelta(minutes=5), 0.12),
    ]
    assert house.hub.tariff.dynamic_import == expected
    assert house.hub.tariff.dynamic_export == expected


# ------------------------------------------------- a price that is no number


@pytest.mark.parametrize("odd", ["nan", "inf", "-inf"])
async def test_haeo_ha_m1_a_price_now_that_is_no_number(
    hass: HomeAssistant, house: House, odd: str
) -> None:
    """The price now is unknown when Amber's sensor does not show a real number."""
    start = at("2026-06-10T01:00")
    amber_home(hass, rows(start + timedelta(minutes=5), (5, 5, 0.12), (4, 30, 0.45)))
    # The forecast sensor would give a price for now by itself, so it is away.
    hass.states.async_set(BUY, "unavailable")
    price_now(hass, BUY_NOW, row(start, 5, odd))
    await house.start({"plan": PLAN})
    assert house.hub.data.price == BASE
    assert house.hub.data.problems["price"] == (
        "There is no live price, so the fallback is used"
    )
    assert buy(house, start + timedelta(minutes=7)) == 0.12
    # The control: a real number in the same sensor is the price now.
    price_now(hass, BUY_NOW, row(start, 5, 0.21))
    await house.minutes(2)
    assert house.hub.data.price == 0.21
    assert "price" not in house.hub.data.problems


@pytest.mark.parametrize("odd", [float("nan"), float("inf"), float("-inf")])
async def test_haeo_ha_m1_a_forecast_that_is_no_number(
    hass: HomeAssistant, house: House, odd: float
) -> None:
    """A coming price that is not a real number is left out, not planned with."""
    start = at("2026-06-10T01:00")
    coming = [
        row(start, 30, 0.12),
        row(start + timedelta(minutes=30), 30, odd),
        # Amber's own better guess is odd here, but the plain price is not.
        row(start + timedelta(minutes=60), 30, 0.45, advanced_price_predicted=odd),
        row(start + timedelta(minutes=90), 30, 0.90, advanced_price_predicted=0.16),
    ]
    amber_home(hass, coming)
    await house.start({"plan": PLAN})
    seen = [buy(house, start + timedelta(minutes=m)) for m in (10, 40, 70, 100)]
    assert seen == [0.12, BASE, 0.45, 0.16]
    assert not house.hub.tariff.is_known(start + timedelta(minutes=40))


# ------------------------------------------------------- a whole made-up day


async def test_amber_i4_both_channels_in_ambers_own_shape(
    hass: HomeAssistant, house: House
) -> None:
    """Both lists, both lengths, long prices, a spike and an estimate are read right."""
    start = at("2026-06-10T01:00")
    five = start + timedelta(minutes=5)
    half = start + timedelta(minutes=30)
    later = start + timedelta(minutes=60)
    buying = [
        *rows(five, (5, 5, 0.2871)),
        row(half, 30, 0.31, spike_status="potential", estimate=True),
        row(
            later,
            30,
            9.5,
            spike_status="spike",
            descriptor="spike",
            estimate=True,
            advanced_price_predicted=14.2068,
        ),
    ]
    selling = [
        *rows(five, (5, 5, 0.0416)),
        row(half, 30, -0.0127, estimate=True),
        row(later, 30, 8.8, spike_status="spike", advanced_price_predicted=12.75),
    ]
    amber_home(hass, buying, selling)
    price_now(hass, BUY_NOW, row(start, 5, 0.26))
    price_now(hass, SELL_NOW, row(start, 5, 0.05))
    house.freezer.move_to(start + timedelta(minutes=1))
    await house.start({"plan": PLAN})
    assert house.hub.data.price == 0.26
    assert house.hub.data.sell == 0.05
    times = [start + timedelta(minutes=m) for m in (5, 29, 30, 60, 89)]
    assert [buy(house, t) for t in times] == [
        0.2871,
        0.2871,
        0.31,
        14.2068,
        14.2068,
    ]
    assert [sell(house, t) for t in times] == [
        0.0416,
        0.0416,
        -0.0127,
        12.75,
        12.75,
    ]
    # After the last row nobody knows, so the typed prices are used.
    end = start + timedelta(minutes=90)
    assert not house.hub.tariff.is_known(end)
    assert buy(house, end) == BASE
    assert sell(house, end) == SOLD
    # From 01:01 to 01:30: 4 minutes at 0.26 and 25 at 0.2871, in 29 minutes.
    # 4 x 0.26 = 1.04 and 25 x 0.2871 = 7.1775, together 8.2175.
    mean = house.hub.tariff.import_over(start + timedelta(minutes=1), half)
    assert mean * 29 == pytest.approx(8.2175, abs=1e-9)
