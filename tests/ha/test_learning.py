# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS learns, what survives a restart, and days that are not 24 hours long."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import FRONIUS, TOU, House, at, part


def saved_day(day: date, **values: Any) -> list[HourRow]:
    """A finished day as it was saved."""
    start = dt_util.start_of_local_day(day)
    end = dt_util.start_of_local_day(day + timedelta(days=1))
    count = round((end.timestamp() - start.timestamp()) / 3600)
    first = int(start.timestamp())
    return [
        HourRow(ts=first + i * 3600, seconds=3600.0, **values) for i in range(count)
    ]


async def start_with(
    house: House, storage: dict[str, Any], rows: list[HourRow], **options: Any
) -> None:
    """Start with a history on disk."""
    entry = await house.start(options)
    hass = house.hass
    assert await hass.config_entries.async_unload(entry.entry_id)
    storage[f"{DOMAIN}.{entry.entry_id}.history"]["data"]["rows"] = [
        r.dump() for r in rows
    ]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


# ----------------------------------------------------------------- learning


async def test_a_day_is_learned_at_midnight(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=2.0, grid_in=2.0)
    await start_with(house, hass_storage, rows)
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(18, abs=2)
    await house.minutes(4)
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(48, abs=3)


@pytest.mark.parametrize(
    ("unusual_hours", "learned"), [(0, True), (1, True), (2, False), (24, False)]
)
async def test_days_away_teach_nothing_even_after_coming_home(
    house: House, hass_storage: dict[str, Any], unusual_hours: int, learned: bool
) -> None:
    """The house says "normal" again, but the day was spent away."""
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=2.0, grid_in=2.0)
    for row in rows[:unusual_hours]:
        row.unusual_s = 3600.0
    await start_with(house, hass_storage, rows)
    assert house.state("select", "household") == "normal"
    await house.minutes(4)
    assert house.hub.load_model.days_learned == int(learned)


async def test_the_household_mode_is_kept_with_each_hour(house: House) -> None:
    await house.start()
    await house.minutes(10)
    select = house.entity("select", "household")
    await house.call("select.select_option", select, option="away")
    await house.minutes(10)
    await house.call("select.select_option", select, option="normal")
    await house.minutes(5)
    (row,) = house.hub.ledger.rows.values()
    assert row.unusual_s == pytest.approx(600, abs=31)
    assert row.seconds == pytest.approx(1500, abs=31)


async def test_no_recorder_is_fine(house: House) -> None:
    await house.start()
    assert house.hub.load_model.days_learned == 0


async def test_a_day_full_of_holes_teaches_nothing(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=2.0, grid_in=2.0)[:18]
    await start_with(house, hass_storage, rows)
    await house.minutes(4)
    assert house.hub.load_model.days_learned == 0
    why = house.attributes("sensor", "trust")["not_learned_yesterday"]
    assert why == "Yesterday has 18 fully measured hours and a day needs 20"


@pytest.mark.parametrize(("hidden", "learned"), [(12, 1), (13, 0)])
async def test_hours_a_car_hides_do_not_stop_the_other_hours(
    house: House, hass_storage: dict[str, Any], hidden: int, learned: int
) -> None:
    """A car without a power reading charges through noon, every day."""
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=2.0, grid_in=2.0)
    await start_with(house, hass_storage, rows)
    for row in rows[8 : 8 + hidden]:
        house.hub.unclear_s[row.ts] = 3600.0
    await house.minutes(4)
    model = house.hub.load_model
    assert model.days_learned == learned
    assert sum(model.days_by_weekday) == learned
    # Noon was never seen and the night was.
    assert (model.predict(3, False, 20.0, 2) == pytest.approx(2.0)) == bool(learned)
    assert model.predict(12, False, 20.0, 2) != pytest.approx(2.0)
    why = house.attributes("sensor", "trust")["not_learned_yesterday"]
    assert (why is None) == bool(learned)
    assert (float(house.state("sensor", "trust")) > 0) == bool(learned)


async def test_a_new_home_is_told_that_the_first_day_has_to_end(house: House) -> None:
    await house.start()
    await house.tick()
    why = house.attributes("sensor", "stage")["not_learned_yesterday"]
    assert why.startswith("HECS learns a day once it is over")


async def test_forecasters_are_scored_against_the_day(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Half of the promised sun came, so tomorrow is promised less."""
    house.freezer.move_to(at("2026-06-10T00:05"))
    await house.start()
    promised = float(house.state("sensor", "solar_today"))
    hub = house.hub
    for row in saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0):
        hour = dt_util.as_local(dt_util.utc_from_timestamp(row.ts)).hour
        if 7 <= hour < 17:
            row.pv = promised / 20
        hub.ledger.rows[row.ts] = row
    before = float(house.state("sensor", "solar_tomorrow"))
    await house.jump(at("2026-06-11T00:01"))
    await house.minutes(6)
    assert float(house.state("sensor", "solar_error")) > 30
    assert float(house.state("sensor", "solar_tomorrow")) < before * 0.95


async def test_the_forecast_is_scored_over_the_same_hours(house: House) -> None:
    """A day with a gap is compared with last week over the hours both days have."""
    await house.start()
    hub = house.hub
    for back in range(14, 6, -1):  # eight full days, the last a Wednesday
        day = date(2026, 6, 10) - timedelta(days=back)
        hub.learn_day(day, saved_day(day, load=1.0, grid_in=1.0))
    assert hub.load_model.days_learned >= 7
    gap = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0)[:-3]
    hub.learn_day(date(2026, 6, 10), gap)
    # Same use in the same hours as last Wednesday: last week's guess was exact.
    assert hub.load_skill.simple.n == 1
    assert hub.load_skill.simple.value == pytest.approx(0.0)


async def test_the_day_so_far_waits_for_the_afternoon(house: House) -> None:
    """The in-day correction is only used on days like those it was tested on."""
    house.freezer.move_to(at("2026-06-10T12:30"))
    await house.start()
    hub = house.hub
    rows = saved_day(date(2026, 6, 10), load=4.0, grid_in=4.0)
    for row in rows[:13]:
        hub.ledger.rows[row.ts] = row
    assert hub._today_ratio(at("2026-06-10T12:30").timestamp()) == 1.0
    afternoon = at("2026-06-10T13:30").timestamp()
    assert hub._today_ratio(afternoon) != 1.0
    for row in rows[:4]:  # nine morning hours are too few
        del hub.ledger.rows[row.ts]
    assert hub._today_ratio(afternoon) == 1.0


async def test_old_holiday_answers_are_dropped(house: House) -> None:
    await house.start()
    hub = house.hub
    hub.holidays = {date(2026, 1, 1): True, date(2026, 6, 9): False}
    await hub._refresh_holidays(date(2026, 6, 10))
    assert hub.holidays == {date(2026, 6, 9): False}


# -------------------------------------------------------------- persistence


async def test_choices_survive_a_restart(hass: HomeAssistant, house: House) -> None:
    """Everything people can set on the dashboard."""
    hass.states.async_set("switch.test_pump", "off")
    hass.states.async_set("switch.test_charger", "off")
    await house.add_inverter()
    entry = await house.start(
        {**FRONIUS, "storm": "binary_sensor.test_storm"},
        [
            part(
                "load",
                "pump",
                "Test pump",
                {
                    "name": "Test pump",
                    "kind": "pool",
                    "entity": "switch.test_pump",
                    "kw": 1.0,
                },
            ),
            part(
                "car",
                "car",
                "Test car",
                {"name": "Test car", "switch": "switch.test_charger"},
            ),
        ],
    )
    chosen = {
        ("select", "household"): ("select_option", "option", "guests"),
        ("select", "car_car_mode"): ("select_option", "option", "smart"),
        ("select", "pump_load_mode"): ("select_option", "option", "cheap"),
        ("number", "reserve"): ("set_value", "value", 35.0),
        ("number", "storm_reserve"): ("set_value", "value", 85.0),
        ("number", "car_car_target"): ("set_value", "value", 65.0),
        ("time", "car_ready_by"): ("set_value", "time", "05:45:00"),
        ("switch", "battery_export"): ("turn_on", None, "on"),
        ("switch", "grid_charging"): ("turn_off", None, "off"),
        ("switch", "control"): ("turn_on", None, "on"),
    }
    for (domain, key), (action, field, value) in chosen.items():
        data = {field: value} if field else {}
        await house.call(f"{domain}.{action}", house.entity(domain, key), **data)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    for (domain, key), (_, _, value) in chosen.items():
        assert house.state(domain, key) == str(value), key


async def test_lessons_survive_a_restart(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], sky: Any
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=2.0, grid_in=2.0, cost=0.5)
    await start_with(house, hass_storage, rows)
    await house.minutes(10)
    money = house.state("sensor", "cost_month")
    use = float(house.state("sensor", "load_tomorrow"))
    sun = float(house.state("sensor", "solar_tomorrow"))
    asked = sky.asked
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(house.state("sensor", "cost_month")) == pytest.approx(
        float(money), abs=0.02
    )
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(use, abs=0.1)
    assert float(house.state("sensor", "solar_tomorrow")) == pytest.approx(sun, abs=0.1)
    assert sky.asked == asked  # a restart is no reason to ask again


@pytest.mark.parametrize(
    "broken",
    [
        {},
        [],
        "x",
        None,
        {"settings": [], "cars": 5},
        {
            "cars": [1],
            "loads": "x",
            "load_care": 3,
            "appliances": [],
            "limit_orphans": 7,
        },
    ],
)
async def test_a_damaged_file_never_stops_the_start(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], broken: Any
) -> None:
    entry = await house.start()
    assert await hass.config_entries.async_unload(entry.entry_id)
    for name in list(hass_storage):
        if name.startswith(DOMAIN):
            hass_storage[name]["data"] = broken
    assert await hass.config_entries.async_setup(entry.entry_id)
    await house.minutes(1)
    assert house.state("switch", "control") == "off"


# ---------------------------------------------------------------- days of 23/25


@pytest.mark.parametrize(
    ("zone", "day", "length"),
    [
        ("Europe/London", date(2026, 3, 29), 23),
        ("Europe/London", date(2026, 10, 25), 25),
        ("Australia/Sydney", date(2026, 4, 5), 25),
        ("Australia/Sydney", date(2026, 10, 4), 23),
        ("Australia/Perth", date(2026, 10, 4), 24),
    ],
)
async def test_clock_changes(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    zone: str,
    day: date,
    length: int,
) -> None:
    """Prices follow the clock on the wall, energy follows real time."""
    await hass.config.async_update(time_zone=zone)
    here = ZoneInfo(zone)

    def wall(when: date, hour: int, minute: int = 0) -> datetime:
        return datetime(when.year, when.month, when.day, hour, minute, tzinfo=here)

    house.freezer.move_to(wall(day - timedelta(days=1), 22, 0))
    await house.start({"plan": TOU})
    slots = house.hub.data.plan.slots
    for one, two in pairwise(slots):
        gap = two.start.timestamp() - one.start.timestamp()
        assert gap == pytest.approx(one.hours * 3600)
    for slot in slots:
        hour = dt_util.as_local(slot.start).hour
        want = 0.08 if hour < 6 else 0.60 if 15 <= hour < 21 else 0.30
        assert slot.buy == want, slot.start
    cheap = [
        s for s in slots if dt_util.as_local(s.start).date() == day and s.buy < 0.1
    ]
    assert sum(s.hours for s in cheap) == pytest.approx(6 + length - 24)
    change = house.hass.states.get(house.entity("sensor", "next_price_change"))
    assert change
    assert dt_util.parse_datetime(change.state) == wall(day, 0)

    await house.jump(wall(day, 6, 1))
    assert float(house.state("sensor", "price")) == 0.30
    await house.jump(wall(day, 15, 1))
    assert float(house.state("sensor", "price")) == 0.60

    # The whole day is learned and paid for once.
    house.freezer.move_to(wall(day, 23, 58))
    assert house.entry
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    rows = saved_day(day, load=1.0, grid_in=1.0, cost=0.1)
    assert len(rows) == length
    name = f"{DOMAIN}.{house.entry.entry_id}.history"
    hass_storage[name]["data"]["rows"] = [r.dump() for r in rows]
    house.load = 0.0
    house.report()
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(house.state("sensor", "cost_today")) == pytest.approx(
        1.0 + 0.1 * length, abs=0.01
    )
    await house.minutes(4)
    assert house.hub.load_model.days_learned == 1
