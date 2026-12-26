# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How careful to be with the solar forecast, learned from finished days."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .test_learning import saved_day, start_with

BASE_DAYS = [(0.25, 0.7, 1.1), (0.5, 1.0, 1.0), (0.25, 1.2, 0.9)]


def teach(house: House, first: date, count: int, **row: Any) -> None:
    """Days that each fell short of a 20 kWh morning forecast."""
    hub = house.hub
    for ahead in range(count):
        day = first + timedelta(days=ahead)
        hub.morning = {
            "day": day.isoformat(),
            "fair": True,
            "total": 20.0,
            "tables": {},
        }
        hub.foresight.end_of_day(day, saved_day(day, **row))


async def test_a_week_of_poor_days(house: House) -> None:
    await house.start()
    await house.tick()
    hub = house.hub
    assert house.state("sensor", "solar_caution") == "unknown"
    teach(house, date(2026, 6, 1), 6, pv=0.5)
    assert hub.foresight.scenarios(BASE_DAYS) is BASE_DAYS
    teach(house, date(2026, 6, 7), 1, pv=0.5)
    assert hub.foresight.hit_rate == 0
    blend = hub.foresight.caution.blend
    assert blend > 0.5
    shifted = hub.foresight.scenarios(BASE_DAYS)
    assert shifted is not BASE_DAYS
    assert all(new[1] < old[1] for new, old in zip(shifted, BASE_DAYS, strict=True))
    assert [new[0] for new in shifted] == [old[0] for old in BASE_DAYS]
    hub.replan()
    await house.tick()
    assert float(house.state("sensor", "solar_caution")) == 0
    attrs = house.attributes("sensor", "solar_caution")
    assert attrs == attrs | {"days": 7, "leaning": round(blend, 2)}
    assert house.sent() == []


async def test_good_days_hit(house: House) -> None:
    await house.start()
    teach(house, date(2026, 6, 1), 7, pv=1.5)
    assert house.hub.foresight.hit_rate == 100
    assert house.hub.foresight.caution.blend < 0.5


async def test_days_that_say_nothing(house: House) -> None:
    """Clipped days, short days and days without a fair forecast are not counted."""
    await house.start()
    hub = house.hub
    teach(house, date(2026, 6, 1), 3, pv=0.5, throttled_s=60.0)
    day = date(2026, 6, 5)
    hub.morning = {"day": day.isoformat(), "fair": True, "total": 20.0, "tables": {}}
    hub.foresight.end_of_day(day, saved_day(day, pv=0.5)[:10])
    hub.morning = {"day": day.isoformat(), "fair": False, "total": 20.0, "tables": {}}
    hub.foresight.end_of_day(day, saved_day(day, pv=0.5))
    hub.morning = {"day": day.isoformat(), "fair": True, "total": None, "tables": {}}
    hub.foresight.end_of_day(day, saved_day(day, pv=0.5))
    hub.morning = {}
    hub.foresight.end_of_day(day, saved_day(day, pv=0.5))
    partial = [HourRow(ts=r.ts, seconds=600.0, pv=0.5) for r in saved_day(day)]
    hub.morning = {"day": day.isoformat(), "fair": True, "total": 20.0, "tables": {}}
    hub.foresight.end_of_day(day, partial)
    assert hub.foresight.caution.days == 0


async def test_no_solar_learns_nothing(house: House) -> None:
    await house.start({"has_solar": False, "solar_power": []})
    teach(house, date(2026, 6, 1), 7, pv=0.5)
    assert house.hub.foresight.caution.days == 0


async def test_it_is_learned_at_midnight(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:50"))
    await start_with(house, hass_storage, saved_day(date(2026, 6, 10), pv=0.5))
    hub = house.hub
    hub.morning = {"day": "2026-06-10", "fair": True, "total": 500.0, "tables": {}}
    await house.minutes(14)
    assert hub.foresight.caution.days == 1
    assert hub.foresight.caution.recent == [True]


async def test_it_survives_a_restart(house: House) -> None:
    entry = await house.start()
    teach(house, date(2026, 6, 1), 7, pv=0.5)
    blend = house.hub.foresight.caution.blend
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.foresight.caution.blend == blend
    assert house.hub.foresight.hit_rate == 0


async def test_an_upgrade_and_a_broken_store(
    house: House, hass_storage: dict[str, Any]
) -> None:
    entry = await house.start()
    await house.tick()
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    saved["foresight"] = {
        "taper": "junk",
        "caution": {"blend": "x", "recent": 5},
        "demand": [],
        "last_month": {"month": 7},
        "once": ["high", None],
    }
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    foresight = house.hub.foresight
    assert foresight.caution.blend == 0.5
    assert foresight.hit_rate is None
    assert foresight.once is None
    assert foresight.last_month is None
    assert foresight.scenarios(BASE_DAYS) is BASE_DAYS


async def test_the_words(house: House) -> None:
    await house.start()
    attrs = house.attributes("sensor", "solar_caution")
    assert attrs["friendly_name"].endswith("Solar forecast hit rate")
    assert attrs["unit_of_measurement"] == "%"


async def test_a_day_missing_sun_hours_is_not_counted(house: House) -> None:
    """Whole-day forecast against part of the day would look like a miss."""
    await house.start()
    hub = house.hub
    day = date(2026, 6, 5)
    rows = saved_day(day, pv=0.5)
    gap = [*rows[:11], *rows[13:]]  # two midday hours never recorded
    hub.morning = {"day": day.isoformat(), "fair": True, "total": 20.0, "tables": {}}
    hub.foresight.end_of_day(day, gap)
    short = [*rows[:11], HourRow(ts=rows[11].ts, seconds=600.0, pv=0.1), *rows[12:]]
    hub.foresight.end_of_day(day, short)
    assert hub.foresight.caution.days == 0
    hub.foresight.end_of_day(day, rows)
    assert hub.foresight.caution.days == 1
