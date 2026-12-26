# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Live prices, prices that have to be asked for, and special prices."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.coordinator import DEMAND_WINDOW
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.price_feed import suggest_live

from .common import CHARGING, FLAT, FRONIUS, HOLDING, TOU, House, at, hours, part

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


@pytest.mark.parametrize("unit", ["EUR/kWh", "ct/kWh", None])
async def test_a_key_that_names_its_unit(
    hass: HomeAssistant, house: House, unit: str | None
) -> None:
    """A list in cents stays in cents, whatever unit the sensor itself is in."""
    rows = curve(at("2026-06-10T01:00"), 6)
    listed = [
        {"start": s.isoformat(), "end": e.isoformat(), "price_ct_per_kwh": p * 100}
        for s, e, p in rows
    ]
    hass.states.async_set(PRICE, "1", {"unit_of_measurement": unit, "prices": listed})
    await house.start({"plan": LIVE})
    for start, _, price in rows:
        assert rate(house, start) == pytest.approx(price)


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
    house.battery = 0.0  # no battery, so the whole load is bought
    house.load = 2.0
    await house.jump(at("2026-06-10T16:00"))
    await house.call("hecs.set_event", price=0.0, end="2026-06-10 17:00:00")
    await house.tick(39, seconds=100)
    house.hub._bills_at = 0.0  # make the bill again on the next update
    await house.tick(seconds=100)  # to 17:07:10
    assert house.hub.tariff.events == []
    # 2 kW from 16:00 is 2 kWh. Only the 30 s before the event cost the peak 0.60:
    # 2 kW x 30 s = 1/60 kWh, which is 0.01. The rest of that hour was free.
    free = house.hub.ledger.rows[int(at("2026-06-10T16:00").timestamp())]
    assert free.grid_in == pytest.approx(2.0)
    assert free.cost == pytest.approx(0.01)
    # 430 s after 17:00 at 0.60: 2 kW x 430 s = 0.2389 kWh, which is 0.1433.
    after = house.hub.ledger.rows[int(at("2026-06-10T17:00").timestamp())]
    assert after.grid_in == pytest.approx(0.2389, abs=1e-4)
    assert after.cost == pytest.approx(0.1433, abs=1e-4)
    today = house.hub.data.today
    assert today is not None
    assert today.supply == 1.0
    assert today.actual == pytest.approx(1.1533, abs=1e-4)  # 1.00 + 0.01 + 0.1433
    # No solar and no battery. It reads -0.01: the 30 s before the event.
    assert today.saved_total == pytest.approx(0, abs=0.02)


# ------------------------------------------------------------- comparing plans


def remember(house: House, days: int, price: float | None) -> None:
    """Give the house some history: 1 kWh from the grid every hour."""
    # The freezer's bare datetime is naive UTC. Converting it with timestamp()
    # would shift the records by the test machine's own UTC offset.
    now = int(datetime.now(UTC).timestamp()) // 3600 * 3600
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
        "battery_retimed_best_case": None,
        "added_by_hecs": False,
    }
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == "unknown"
    shown = house.attributes("sensor", "cheapest_plan")["last_30_days"]
    assert shown["Live plan"] == "not comparable"
    with pytest.raises(ServiceValidationError, match="live prices"):
        await house.call("hecs.what_if", battery_kwh=20)


@pytest.mark.parametrize(
    ("rate", "shown", "saving"),
    [
        (0.295, "Test plan", 1.2),  # more than 1.00, but under 2 % of the cost
        (0.29, "Cheaper", 2.4),  # more than both
    ],
)
async def test_another_plan_must_be_clearly_cheaper(
    house: House, rate: float, shown: str, saving: float
) -> None:
    other = part(
        "plan", "p1", "Cheaper", {**FLAT, "plan_name": "Cheaper", "base_rate": rate}
    )
    await house.start({"plan": FLAT}, [other])
    remember(house, 10, None)
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == shown
    attrs = house.attributes("sensor", "cheapest_plan")
    assert attrs["switch_would_save"] == pytest.approx(saving, abs=0.05)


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


# ------------------------------------------------------------ Amber Electric

SITE = "01TESTSITE"
AMBER_NOW = "sensor.amber_now"
DEMAND = "binary_sensor.amber_demand"


def amber(hass: HomeAssistant) -> MockConfigEntry:
    """Amber's integration, with the entities HECS looks for."""
    entry = MockConfigEntry(domain="amberelectric", title="Amber")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for domain, unique_id, name in (
        ("sensor", f"{SITE}-forecasts-general", "test_price"),
        ("sensor", f"{SITE}-current-general", "amber_now"),
        ("sensor", f"{SITE}-forecasts-feed_in", "amber_feed_in"),
        ("binary_sensor", f"{SITE}-demand_window", "amber_demand"),
    ):
        registry.async_get_or_create(
            domain,
            "amberelectric",
            unique_id,
            suggested_object_id=name,
            config_entry=entry,
        )
    return entry


def five_minutes(start: datetime, prices: list[float]) -> list[Any]:
    step = timedelta(minutes=5)
    return [(start + i * step, start + (i + 1) * step, p) for i, p in enumerate(prices)]


async def test_amber_prices_every_five_minutes(
    hass: HomeAssistant, house: House
) -> None:
    """The price now, Amber's own better forecast, and slots averaged over both."""
    asked: list[dict[str, Any]] = []
    working = True
    now = at("2026-06-10T01:00")
    coming = five_minutes(now + timedelta(minutes=5), [0.10] * 5 + [0.40] * 31)

    async def answer(call: ServiceCall) -> dict[str, Any]:
        asked.append(dict(call.data))
        if not working:
            raise ServiceValidationError("No connection")
        return {
            "forecasts": [
                {
                    "start_time": s.isoformat(),
                    "end_time": e.isoformat(),
                    "per_kwh": 0.90,  # the plain forecast is worse than Amber's own
                    "advanced_price_predicted": p,
                }
                for s, e, p in coming
            ]
        }

    entry = amber(hass)
    hass.services.async_register(
        "amberelectric",
        "get_forecasts",
        answer,
        supports_response=SupportsResponse.ONLY,
    )
    # The forecast sensor shows the next five minutes, and its own list is plainer.
    hass.states.async_set(
        PRICE,
        "0.21",
        SHAPES["amber"](five_minutes(now + timedelta(minutes=5), [0.33] * 36)),
    )
    hass.states.async_set(
        AMBER_NOW,
        "0.20",
        {
            "start_time": now.isoformat(),
            "end_time": (now + timedelta(minutes=5)).isoformat(),
        },
    )
    await house.start({"plan": LIVE})
    assert asked[0] == {"config_entry_id": entry.entry_id, "channel_type": "general"}
    assert float(house.state("sensor", "price")) == pytest.approx(0.20)
    assert rate(house, now + timedelta(minutes=7)) == pytest.approx(0.10)
    assert rate(house, now + timedelta(minutes=40)) == pytest.approx(0.40)
    first = house.hub.slots[0]
    end = first.start + timedelta(hours=first.hours)
    weighted = house.hub.tariff.import_over(first.start, end)
    assert first.buy == pytest.approx(weighted)
    assert 0.10 < first.buy < 0.20

    count = len(asked)
    await house.minutes(2)
    assert len(asked) > count  # Amber is read again every minute

    working = False
    await house.minutes(20)
    # Amber's own forecast is stale now, so the sensor's list is trusted again.
    assert rate(house, at("2026-06-10T02:00")) == pytest.approx(0.33)
    assert house.hub.last_update_success


async def test_amber_without_its_action_uses_the_sensor(
    hass: HomeAssistant, house: House
) -> None:
    amber(hass)
    now = at("2026-06-10T01:00")
    hass.states.async_set(
        PRICE,
        "0.21",
        SHAPES["amber"](five_minutes(now + timedelta(minutes=5), [0.33] * 36)),
    )
    await house.start({"plan": LIVE})
    assert rate(house, at("2026-06-10T02:00")) == pytest.approx(0.33)


async def follow(house: House, until: str) -> list[str]:
    """Let time pass and note every mode the inverter is set to."""
    seen = [house.mode]
    while house.freezer() < at(until).replace(tzinfo=None) - at(until).utcoffset():
        await house.tick(seconds=120)
        if house.mode != seen[-1]:
            seen.append(house.mode)
    return seen


def cheap_night(start: datetime) -> dict[str, Any]:
    """Half-hour prices like a time-of-use plan: cheap night, dear evening."""
    rows = []
    for i in range(80):
        begin = start + timedelta(minutes=30 * i)
        hour = begin.astimezone(start.tzinfo).hour
        price = 0.08 if hour < 6 else 0.60 if 15 <= hour < 21 else 0.30
        rows.append((begin, begin + timedelta(minutes=30), price))
    return SHAPES["amber"](rows)


async def test_no_grid_charging_in_amber_demand_window(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The network bills the highest use in the window, so the battery runs the house."""
    sky.peak = 150
    house.soc = 40
    amber(hass)
    hass.states.async_set(PRICE, "0.08", cheap_night(at("2026-06-10T00:00")))
    hass.states.async_set(DEMAND, "on")
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": LIVE})
    await house.control()
    seen = await follow(house, "2026-06-10T02:00")
    assert CHARGING not in seen
    assert HOLDING not in seen
    assert house.state("sensor", "battery_action") == "self_use"
    assert house.state("sensor", "why") == DEMAND_WINDOW
    # A person's own order still wins.
    await house.call("hecs.charge_battery", target=90)
    await house.minutes(2)
    assert house.mode == CHARGING
    await house.call("hecs.back_to_auto")
    hass.states.async_set(DEMAND, "off")
    assert {CHARGING, HOLDING} & set(await follow(house, "2026-06-10T05:00"))


async def test_company_sensors_are_found(hass: HomeAssistant) -> None:
    amber(hass)
    assert suggest_live(hass, "amberelectric") == (PRICE, "sensor.amber_feed_in")
    octopus = MockConfigEntry(domain="octopus_energy", title="Octopus")
    octopus.add_to_hass(hass)
    registry = er.async_get(hass)
    for unique_id in ("import_day_rates", "export_day_rates", "import_rate"):
        name = {
            "import_day_rates": "octopus_energy_electricity_1_current_day_rates",
            "export_day_rates": "octopus_energy_electricity_1_export_current_day_rates",
            "import_rate": "octopus_energy_electricity_1_current_rate",
        }[unique_id]
        domain = "sensor" if unique_id == "import_rate" else "event"
        registry.async_get_or_create(
            domain,
            "octopus_energy",
            unique_id,
            suggested_object_id=name,
            config_entry=octopus,
        )
    assert suggest_live(hass, "octopus_energy") == (
        "event.octopus_energy_electricity_1_current_day_rates",
        "event.octopus_energy_electricity_1_export_current_day_rates",
    )
    nordpool = MockConfigEntry(domain="nordpool", title="Nord Pool")
    nordpool.add_to_hass(hass)
    for unique_id, name, unit in (
        ("SE3-current_price", "nord_pool_se3_current_price", "SEK/kWh"),
        ("SE3-daily_average", "nord_pool_se3_daily_average", "SEK/kWh"),
        ("SE3-updated", "nord_pool_se3_last_updated", None),
    ):
        found = registry.async_get_or_create(
            "sensor",
            "nordpool",
            unique_id,
            suggested_object_id=name,
            config_entry=nordpool,
        )
        hass.states.async_set(found.entity_id, "1", {"unit_of_measurement": unit})
    assert suggest_live(hass, "nordpool") == (
        "sensor.nord_pool_se3_current_price",
        None,
    )
    assert suggest_live(hass, "tibber") == (None, None)


@pytest.mark.parametrize("buyback", [False, True])
async def test_automatic_offers_keep_configured_buyback(
    hass: HomeAssistant, house: House, buyback: bool
) -> None:
    """An automatic offer cannot add export credits the house does not get."""
    await hass.config.async_update(time_zone="Australia/Perth")
    own = {
        **TOU,
        "export_rate": 0.04 if buyback else 0.0,
        "windows": list(TOU["windows"]),
    }
    if buyback:
        own["windows"].append(
            {
                "name": "Morning credit",
                "direction": "export",
                "start": "08:00",
                "end": "10:00",
                "rate": 0.11,
            }
        )
    manual = "Synergy Midday Saver"
    offer = part(
        "plan", "p1", manual, {**FLAT, "plan_name": manual, "export_rate": 0.13}
    )
    await house.start({"plan": own, "has_battery": False}, [offer])
    # The action needs a whole local day, so the 24 hours end at midnight.
    house.freezer.move_to(at("2026-06-11T00:00"))
    remember(house, 1, None)
    for row in house.hub.ledger.rows.values():
        row.grid_in = 0.0
    baseline = await house.call("hecs.compare_plans", days=7)
    assert baseline
    costs = {p["plan"]: p["cost"] for p in baseline["plans"]}
    for row in house.hub.ledger.rows.values():
        row.grid_out = 1.0
    answer = await house.call("hecs.compare_plans", days=7)
    assert answer
    assert len(answer["plans"]) == len(costs) == 4
    for plan in answer["plans"]:
        name = plan["plan"]
        assert plan["added_by_hecs"] is (name not in {manual, own["plan_name"]})
        credit = 22 * 0.04 + 2 * 0.11 if buyback else 0.0
        assert costs[name] - plan["cost"] == pytest.approx(
            24 * 0.13 if name == manual else credit
        )
    automatic = {p.name: p for p in house.hub.company_plans}
    assert (
        automatic["Synergy EV Add-On"].import_rate(at("2026-06-10T16:00")) == 0.553253
    )


async def test_synergy_plans_are_compared_in_perth(
    hass: HomeAssistant, house: House
) -> None:
    """Checked plans sold where the house is are compared without being added."""
    await hass.config.async_update(time_zone="Australia/Perth")
    await house.start()
    remember(house, 10, 0.10)
    answer = await house.call("hecs.compare_plans", days=11)
    assert answer
    shown = {p["plan"]: p for p in answer["plans"]}
    assert set(shown) == {
        "Test plan",
        "Synergy EV Add-On",
        "Synergy Midday Saver",
        "Synergy Home Plan (A1)",
    }
    assert shown["Synergy Home Plan (A1)"]["added_by_hecs"] is True
    assert shown["Test plan"]["added_by_hecs"] is False
    for plan in shown.values():
        best = plan["battery_retimed_best_case"]
        assert best is not None
        assert best <= plan["cost"] + 0.01
    house.hub.forget_bills()
    await house.tick()
    marks = house.attributes("sensor", "cheapest_plan")
    assert set(marks["added_by_hecs"]) == set(shown) - {"Test plan"}
    assert set(marks["battery_retimed_best_case"]) == set(shown)
