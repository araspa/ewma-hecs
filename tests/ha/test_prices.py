"""Live prices, prices that have to be asked for, and special prices."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import TOU, House, at, hours, part

PRICE = "sensor.test_price"
LIVE: dict[str, Any] = {
    "plan_type": "live",
    "plan_name": "Live plan",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [],
    "live_import": PRICE,
}


def curve(start: datetime, count: int, step_h: float = 1.0) -> list[Any]:
    """(start, end, price): 1 cent, 2 cents, 3 cents and so on."""
    return [
        (start + hours(i * step_h), start + hours((i + 1) * step_h), (i + 1) / 100)
        for i in range(count)
    ]


def rate(house: House, when: datetime) -> float:
    """The price HECS plans with at a moment."""
    return house.hub.tariff.import_rate(when)


SHAPES: dict[str, Any] = {
    "amber": lambda rows: {
        "forecasts": [
            {
                "duration": 60,
                "start_time": s.isoformat(),
                "end_time": e.isoformat(),
                "per_kwh": p,
                "spike_status": "none",
            }
            for s, e, p in rows
        ]
    },
    "octopus": lambda rows: {
        "rates": [{"start": s, "end": e, "value_inc_vat": p} for s, e, p in rows]
    },
    "nordpool_hacs": lambda rows: {
        "raw_today": [{"start": s, "end": e, "value": p} for s, e, p in rows[:23]],
        "raw_tomorrow": [{"start": s, "end": e, "value": p} for s, e, p in rows[23:]],
        "today": [p for _, _, p in rows[:23]],
    },
    "entsoe": lambda rows: {
        "prices_today": [{"time": str(s), "price": p} for s, _, p in rows[:23]],
        "prices_tomorrow": [{"time": str(s), "price": p} for s, _, p in rows[23:]],
    },
}


@pytest.mark.parametrize("shape", SHAPES)
async def test_shapes_people_have(
    hass: HomeAssistant, house: House, shape: str
) -> None:
    """The price now, and every coming price, from the attributes of one sensor."""
    rows = curve(at("2026-06-10T01:00"), 40)
    state = "0.01" if shape != "octopus" else "2026-06-09T15:00:00+00:00"
    entity = PRICE if shape != "octopus" else "event.test_rates"
    hass.states.async_set(entity, state, SHAPES[shape](rows))
    await house.start({"plan": {**LIVE, "live_import": entity, "live_extra": 0.1}})
    assert float(house.state("sensor", "price")) == pytest.approx(0.11)
    assert house.state("sensor", "price_period") == "Live price"
    for start, end, price in rows:
        assert rate(house, start) == pytest.approx(price + 0.1)
        assert rate(house, end - timedelta(minutes=1)) == pytest.approx(price + 0.1)
    assert rate(house, rows[-1][1]) == 0.30
    buys = [round(s.buy, 4) for s in house.hub.slots[:4]]
    assert buys == [0.11, 0.11, 0.12, 0.12]
    assert house.state("binary_sensor", "problem") == "off"


@pytest.mark.parametrize(
    ("unit", "factor"),
    [("AUD/kWh", 1), ("c/kWh", 0.01), ("EUR/MWh", 0.001), ("öre/kWh", 0.01)],
)
async def test_price_units(
    hass: HomeAssistant, house: House, unit: str, factor: float
) -> None:
    hass.states.async_set(PRICE, "25", {"unit_of_measurement": unit})
    await house.start({"plan": LIVE})
    assert float(house.state("sensor", "price")) == pytest.approx(25 * factor)


async def test_selling_prices_and_negative_prices(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "-0.05")
    hass.states.async_set("sensor.test_feed_in", "-0.02")
    await house.start({"plan": {**LIVE, "live_export": "sensor.test_feed_in"}})
    assert float(house.state("sensor", "price")) == -0.05
    assert float(house.state("sensor", "sell_price")) == -0.02


async def test_a_missing_price_is_said_and_the_fallback_used(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "unavailable")
    await house.start({"plan": LIVE})
    assert float(house.state("sensor", "price")) == 0.30
    assert "fallback" in house.hub.data.problems["price"]
    hass.states.async_set(PRICE, "0.12")
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.12
    assert "price" not in house.hub.data.problems


async def test_prices_are_kept_while_the_sensor_is_away(
    hass: HomeAssistant, house: House
) -> None:
    rows = curve(at("2026-06-10T00:00"), 24)
    hass.states.async_set(PRICE, "0.02", SHAPES["amber"](rows))
    await house.start({"plan": LIVE})
    hass.states.async_set(PRICE, "unavailable")
    await house.jump(at("2026-06-10T05:10"))
    assert float(house.state("sensor", "price")) == pytest.approx(0.06)
    assert "price" not in house.hub.data.problems


# ------------------------------------------------------- prices to be asked for


def owned(
    hass: HomeAssistant, domain: str, unique_id: str, home: str | None = None
) -> MockConfigEntry:
    """Make the price sensor belong to another integration."""
    entry = MockConfigEntry(domain=domain, title="Prices")
    entry.add_to_hass(hass)
    device = None
    if home:
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(domain, home)}, name=home
        )
    found = er.async_get(hass).async_get_or_create(
        "sensor",
        domain,
        unique_id,
        suggested_object_id="test_price",
        config_entry=entry,
        device_id=device.id if device else None,
    )
    assert found.entity_id == PRICE
    return entry


async def test_nord_pool_built_into_home_assistant(
    hass: HomeAssistant, house: House
) -> None:
    """Its sensor only knows the price now. The rest is behind an action."""
    asked: list[dict[str, Any]] = []
    days = {"2026-06-09": 24, "2026-06-10": 0}  # tomorrow is not published yet

    async def answer(call: ServiceCall) -> dict[str, Any]:
        asked.append(dict(call.data))
        # The price day starts at midnight in Norway, 22:00 UTC the day before.
        start = at(f"{call.data['date']}T00:00:00+02:00")
        rows = curve(start, days[call.data["date"]])
        return {
            "SE3": [
                {"start": s.isoformat(), "end": e.isoformat(), "price": p * 1000}
                for s, e, p in rows
            ]
        }

    entry = owned(hass, "nordpool", "SE3-current_price")
    hass.services.async_register(
        "nordpool",
        "get_prices_for_date",
        answer,
        supports_response=SupportsResponse.ONLY,
    )
    hass.states.async_set(PRICE, "0.18", {"unit_of_measurement": "SEK/kWh"})
    await house.start({"plan": {**LIVE, "live_extra": 1.0}})
    assert asked[0] == {
        "config_entry": entry.entry_id,
        "date": "2026-06-09",  # still yesterday in Norway
        "areas": ["SE3"],
    }
    start = at("2026-06-09T00:00:00+02:00")
    # 01:00 in the house is 17:00 in Norway: the 18th hour, 18 cents.
    assert float(house.state("sensor", "price")) == pytest.approx(1.18)
    assert rate(house, start + hours(20.5)) == pytest.approx(1.21)
    assert rate(house, start + hours(25)) == 0.30

    days["2026-06-10"] = 24
    count = len(asked)
    await house.minutes(5)
    assert len(asked) == count  # it does not keep asking
    await house.jump(at("2026-06-10T02:05"))
    assert len(asked) > count
    assert rate(house, start + hours(25)) == pytest.approx(1.02)


async def test_prices_survive_an_action_that_fails(
    hass: HomeAssistant, house: House
) -> None:
    working = True

    async def answer(call: ServiceCall) -> dict[str, Any]:
        if not working:
            raise ServiceValidationError("No connection")
        start = at(f"{call.data['date']}T00:00:00+02:00")
        return {
            "SE3": [
                {"start": s.isoformat(), "end": e.isoformat(), "price": p * 1000}
                for s, e, p in curve(start, 24)
            ]
        }

    owned(hass, "nordpool", "SE3-current_price")
    hass.services.async_register(
        "nordpool",
        "get_prices_for_date",
        answer,
        supports_response=SupportsResponse.ONLY,
    )
    hass.states.async_set(PRICE, "0.18")
    await house.start({"plan": LIVE})
    later = at("2026-06-10T09:30")
    before = rate(house, later)
    assert before != 0.30
    working = False
    await house.jump(at("2026-06-10T03:05"))
    assert rate(house, later) == before
    assert house.hub.last_update_success


async def test_today_is_used_when_tomorrow_fails(
    hass: HomeAssistant, house: House
) -> None:
    broken = False

    async def answer(call: ServiceCall) -> dict[str, Any]:
        if broken and call.data["date"] == "2026-06-10":
            raise ServiceValidationError("Not yet")
        start = at(f"{call.data['date']}T00:00:00+02:00")
        return {
            "SE3": [
                {
                    "start": s.isoformat(),
                    "end": e.isoformat(),
                    "price": (p + (0.5 if broken else 0)) * 1000,
                }
                for s, e, p in curve(start, 24)
            ]
        }

    owned(hass, "nordpool", "SE3-current_price")
    hass.services.async_register(
        "nordpool",
        "get_prices_for_date",
        answer,
        supports_response=SupportsResponse.ONLY,
    )
    hass.states.async_set(PRICE, "0.18")
    await house.start({"plan": LIVE})
    today, tomorrow = at("2026-06-10T05:30"), at("2026-06-10T09:30")
    old_today, old_tomorrow = rate(house, today), rate(house, tomorrow)
    broken = True
    await house.jump(at("2026-06-10T02:05"))
    assert rate(house, today) == pytest.approx(old_today + 0.5)
    assert rate(house, tomorrow) == old_tomorrow != 0.30


async def test_tibber_asks_for_the_right_home(
    hass: HomeAssistant, house: House
) -> None:
    asked: list[dict[str, Any]] = []

    async def answer(call: ServiceCall) -> dict[str, Any]:
        asked.append(dict(call.data))
        rows = curve(at("2026-06-10T00:00"), 48)
        return {
            "prices": {
                "Cabin": [
                    {"start_time": s.isoformat(), "price": 9.0} for s, _, _ in rows
                ],
                "Flat": [{"start_time": s.isoformat(), "price": p} for s, _, p in rows],
            }
        }

    owned(hass, "tibber", "abc", home="Flat")
    hass.services.async_register(
        "tibber", "get_prices", answer, supports_response=SupportsResponse.ONLY
    )
    hass.states.async_set(PRICE, "0.02", {"unit_of_measurement": "EUR/kWh"})
    await house.start({"plan": LIVE})
    assert at(asked[0]["start"]) == at("2026-06-10T00:00")
    assert at(asked[0]["end"]) == at("2026-06-12T00:00")
    assert rate(house, at("2026-06-11T12:30")) == pytest.approx(0.37)


# -------------------------------------------------------------- special prices


async def test_an_event_beats_the_plan_and_ends(house: House) -> None:
    await house.start()
    await house.call("hecs.set_event", price=0.0, hours=2)
    assert float(house.state("sensor", "price")) == 0.0
    assert house.state("sensor", "price_period") == "Event"
    assert house.state("binary_sensor", "cheap_power") == "on"
    await house.jump(at("2026-06-10T03:01"))
    assert float(house.state("sensor", "price")) == 0.08


async def test_events_survive_a_restart(hass: HomeAssistant, house: House) -> None:
    entry = await house.start()
    await house.call("hecs.set_event", price=0.0, hours=1)
    await house.call(
        "hecs.set_event",
        price=0.9,
        start="2026-06-10 17:00:00",
        end="2026-06-10 19:00:00",
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
    house.freezer.move_to(at("2026-06-10T04:00"))
    house.report()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(house.hub.tariff.events) == 1  # the first one is over
    assert rate(house, at("2026-06-10T18:00")) == 0.9
    assert rate(house, at("2026-06-10T19:00")) == 0.60


async def test_broken_saved_events_are_ignored(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    entry = await house.start()
    assert await hass.config_entries.async_unload(entry.entry_id)
    for broken in ([["x", "y", 1], [], None, ["2026-06-11T01:00:00"]], "nonsense", 5):
        hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["events"] = broken
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert house.hub.tariff.events == []
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_free_hour_is_billed_as_free(house: House) -> None:
    """The bill must remember the special price after the event is over."""
    await house.start({"has_battery": False, "has_solar": False, "plan": TOU})
    house.load = 2.0
    await house.jump(at("2026-06-10T16:00"))
    await house.call("hecs.set_event", price=0.0, end="2026-06-10 17:00:00")
    await house.tick(40, seconds=100)
    assert house.hub.tariff.events == []
    today = house.hub.data.today
    assert today is not None
    spent = sum(r.cost for r in house.hub.ledger.rows.values())
    assert today.actual - today.supply == pytest.approx(spent)
    assert today.saved_total == pytest.approx(0, abs=0.02)


# ------------------------------------------------------------- comparing plans


def remember(house: House, days: int, price: float | None) -> None:
    """Give the house some history: 1 kWh from the grid every hour."""
    now = int(house.freezer().timestamp()) // 3600 * 3600
    for back in range(1, days * 24 + 1):
        house.hub.ledger.rows[now - back * 3600] = HourRow(
            ts=now - back * 3600,
            load=1.0,
            grid_in=1.0,
            cost=price or 0.0,
            seconds=3600,
            price_in=price,
            price_out=None if price is None else 0.0,
        )


OTHER = part(
    "plan", "p1", "Flat offer", {**TOU, "plan_name": "Flat offer", "windows": []}
)


async def test_own_live_plan_is_compared_at_recorded_prices(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "0.12")
    await house.start({"plan": {**LIVE, "base_rate": 9.0}}, [OTHER])
    remember(house, 10, 0.10)
    answer = await house.call("hecs.compare_plans", days=11)
    assert answer
    best, other = answer["plans"]
    assert (best["plan"], best["comparable"]) == ("Live plan", True)
    assert best["cost"] == pytest.approx(240 * 0.10 + 11, abs=1.01)
    assert other["cost"] == pytest.approx(240 * 0.30 + 11, abs=1.01)


async def test_a_live_plan_without_recorded_prices_says_so(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(PRICE, "0.12")
    await house.start({"plan": {**LIVE, "base_rate": 0.01}}, [OTHER])
    remember(house, 10, None)
    answer = await house.call("hecs.compare_plans", days=11)
    assert answer
    assert answer["days"] == 10
    assert answer["plans"][-1] == {
        "plan": "Live plan",
        "cost": None,
        "comparable": False,
    }
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == "unknown"
    shown = house.attributes("sensor", "cheapest_plan")["last_30_days"]
    assert shown["Live plan"] == "not comparable"
    with pytest.raises(ServiceValidationError, match="live prices"):
        await house.call("hecs.what_if", battery_kwh=20)


async def test_another_live_plan_cannot_be_compared(house: House) -> None:
    live = part("plan", "p1", "Wild", {**LIVE, "plan_name": "Wild"})
    await house.start(
        None,
        [
            live,
            part("plan", "p2", "Dear", {**TOU, "plan_name": "Dear", "base_rate": 2.0}),
        ],
    )
    remember(house, 8, None)
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == "Test plan"
    shown = house.attributes("sensor", "cheapest_plan")["last_30_days"]
    assert shown["Wild"] == "not comparable"
    assert shown["Dear"] > shown["Test plan"]
