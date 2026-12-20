# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money insights are plain arithmetic on measured hours, checked by hand here."""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.insights import (
    Insight,
    _band,
    _kwh,
    _span,
    insights,
)
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.tariff import Tariff, Window

START = datetime(2026, 7, 1, tzinfo=UTC)
# Off peak 0.15 from 00:00 to 06:00, peak 0.50 from 15:00 to 21:00, else 0.30.
TOU = Tariff(
    "TOU",
    base_rate=0.30,
    windows=[Window("Off peak", 0.15, 0, 360), Window("Peak", 0.50, 900, 1260)],
    export_rate=0.05,
)
FLAT = Tariff("Flat", base_rate=0.30, export_rate=0.05)
HYPE = re.compile(r"supercharge|seamless|unlock|magic|revolutioni|game.?chang", re.I)


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def history(days, hours=None, first=0, seconds=3600.0):
    """Whole days of rows; `hours` maps an hour of the day to its energy fields."""
    rows = []
    for day in range(first, first + days):
        for hour in range(24):
            ts = int((START + timedelta(days=day, hours=hour)).timestamp())
            fields = (hours or {}).get(hour, {})
            rows.append(HourRow(ts=ts, seconds=seconds, **fields))
    return rows


def find(rows, tariff=TOU, **options) -> dict[str, Insight]:
    options.setdefault("has_battery", False)
    options.setdefault("limit", 10)
    return {i.key: i for i in insights(rows, tariff, clock, **options)}


def yearly(per_day: float) -> float:
    return pytest.approx(per_day * 365, abs=0.01)


def test_car_on_dear_power() -> None:
    rows = history(
        7,
        {
            2: {"ev": 5, "grid_in": 5, "load": 5},  # off peak: the cheapest, free
            10: {"ev": 2, "grid_in": 1, "load": 2, "pv": 1},  # car share 1 kWh
            18: {"ev": 7, "grid_in": 7, "load": 7},  # peak
        },
    )
    found = find(rows)
    assert set(found) == {"car_on_dear_power"}
    car = found["car_on_dear_power"]
    # Each day: 7 kWh x (0.50 - 0.15) + 1 kWh x (0.30 - 0.15) = 2.45 + 0.15 = 2.60.
    assert car.yearly == yearly(2.60)
    assert car.days == 7
    assert car.title == "The car charged at dearer times"
    # 8 kWh a day for 7 days.
    assert car.detail == (
        "56 kWh of car charging came from the grid above the day's cheapest rate "
        "in one week. Charging cheaper is worth about {money} a year."
    )
    assert car.action == "Charge the car in the cheapest hours or on spare sun."


def test_flex_counts_after_the_car() -> None:
    rows = history(7, {18: {"ev": 3, "flex": 4, "grid_in": 5, "load": 7}})
    found = find(rows)
    assert set(found) == {"car_on_dear_power", "flex_on_dear_power"}
    # Car takes 3 of the 5 kWh bought: 3 x 0.35 = 1.05 a day.
    assert found["car_on_dear_power"].yearly == yearly(1.05)
    # The loads get the other 2 kWh: 2 x 0.35 = 0.70 a day. The house gets none.
    flex = found["flex_on_dear_power"]
    assert flex.yearly == yearly(0.70)
    assert flex.title == "Controlled loads ran at dearer times"
    assert flex.detail.startswith("14 kWh for the loads HECS controls")
    assert flex.action == "Let the loads run in the cheapest hours or on spare sun."


SUN_DAY = {
    8: {"grid_in": 1, "load": 1},  # before selling: not part of the finding
    12: {"pv": 5, "grid_out": 3, "load": 2},
    13: {"pv": 2, "grid_out": 1, "load": 1},
    19: {"grid_in": 2, "load": 2},
    22: {"grid_in": 3, "load": 3},
}


def test_sun_sold_then_bought_without_a_battery() -> None:
    found = find(history(7, SUN_DAY))
    sun = found["sun_sold_then_bought"]
    # Sold 4 kWh at 0.05. Bought 5 kWh later: (2 x 0.50 + 3 x 0.30) / 5 = 0.38.
    # min(4, 5) x (0.38 - 0.05) = 1.32 a day.
    assert sun.yearly == yearly(1.32)
    assert sun.title == "Sun sold, then power bought back"
    assert sun.detail == (
        "On 7 of 7 days the house sold sun, then bought 28 kWh back later the same "
        "day. Keeping that sun is worth about {money} a year."
    )
    assert sun.action == (
        "Run the washing, the dishwasher or the pool pump while the sun is up, "
        "or think about a battery."
    )
    # The evening peak hour is the house's own use: 2 x 0.35 = 0.70 a day.
    assert found["peak_share"].yearly == yearly(0.70)


def test_sun_with_a_full_battery_says_it_is_too_small() -> None:
    day = {**SUN_DAY, 10: {"pv": 9, "batt_in": 9}}  # took in 90% of 10 kWh
    sun = find(history(7, day), has_battery=True, battery_kwh=10)
    assert sun["sun_sold_then_bought"].action == (
        "The battery filled up early on most of those days, so a bigger one would "
        "keep more sun."
    )


def test_sun_with_room_in_the_battery_says_lower_the_reserve() -> None:
    day = {**SUN_DAY, 10: {"pv": 2, "batt_in": 2}}  # took in only 2 of 10 kWh
    for size in (10.0, 0.0):
        sun = find(history(7, day), has_battery=True, battery_kwh=size)
        assert sun["sun_sold_then_bought"].action == (
            "Lower the battery reserve so it has room for the sun each morning."
        )


def test_sun_needs_power_bought_later_at_a_higher_rate() -> None:
    sold_last = {8: {"grid_in": 1}, 20: {"grid_out": 2}}  # nothing bought after
    assert "sun_sold_then_bought" not in find(history(7, sold_last))
    rich = Tariff("Rich", base_rate=0.30, export_rate=0.60)  # selling pays more
    assert "sun_sold_then_bought" not in find(history(7, SUN_DAY), rich)
    noise = {12: {"grid_out": 0.04}, 22: {"grid_in": 3}}  # under the noise floor
    assert "sun_sold_then_bought" not in find(history(7, noise), FLAT)


def test_peak_share_names_the_hours_from_the_rows() -> None:
    rows = history(7, {h: {"grid_in": 1, "load": 1} for h in range(15, 21)})
    peak = find(rows)["peak_share"]
    # 6 kWh a day in the 0.50 band, 0.35 above off peak: 2.10 a day.
    assert peak.yearly == yearly(2.10)
    assert peak.title == "Power bought at the dearest rate"
    assert peak.detail == (
        "The house bought 42 kWh at the dearest rate in one week, not counting the "
        "car and the controlled loads. Buying it at the cheapest rate is worth "
        "about {money} a year."
    )
    assert peak.action == (
        "Run what you can outside the dearest hours, between 15:00 and 21:00."
    )


def test_peak_band_can_wrap_past_midnight() -> None:
    wrap = Tariff(
        "Wrap",
        base_rate=0.30,
        windows=[Window("Peak", 0.50, 1320, 120), Window("Cheap", 0.15, 600, 900)],
    )
    rows = history(7, {h: {"grid_in": 1} for h in range(24)})
    peak = find(rows, wrap)["peak_share"]
    assert peak.action.endswith("between 22:00 and 02:00.")


def test_peak_band_that_moves_every_day_is_not_named() -> None:
    rows = []
    for day in range(8):
        dear = range(12) if day < 4 else range(12, 24)
        for row in history(1, {h: {"grid_in": 1} for h in range(24)}, first=day):
            hour = clock(row.ts).hour
            row.price_in = 0.50 if hour in dear else 0.15
            row.price_out = 0.0
            rows.append(row)
    peak = find(rows)["peak_share"]
    assert peak.action == "Run what you can outside the dearest hours."
    assert _band(Counter(range(24))) == ""
    # The longest run wins over a shorter one later in the day.
    assert _band(Counter([1, 2, 3, 10])) == "between 01:00 and 04:00"


def test_peak_needs_two_rates_and_a_plan_price() -> None:
    rows = history(7, {h: {"grid_in": 1, "ev": 0.5} for h in range(24)})
    assert find(rows, FLAT) == {}


def test_live_prices_use_the_recorded_cheapest_and_skip_the_band() -> None:
    live = Tariff("Live", base_rate=0.30, live=True)
    rows = history(7, {18: {"ev": 5, "grid_in": 5}, 19: {"grid_in": 4}})
    for row in rows:
        hour = clock(row.ts).hour
        row.price_in = {2: 0.10, 18: 0.40, 19: 0.40}.get(hour, 0.25)
        row.price_out = 0.05
    found = find(rows, live)
    # Cheapest is the recorded 0.10, not the plan's 0.30: 5 x 0.30 = 1.50 a day.
    assert set(found) == {"car_on_dear_power"}
    assert found["car_on_dear_power"].yearly == yearly(1.50)


IDLE_DAY = {
    14: {"soc": 90.0},
    18: {"grid_in": 3, "load": 3},
    20: {"batt_out": 1, "load": 1},
}


def test_battery_left_unused() -> None:
    found = find(history(7, IDLE_DAY), has_battery=True, battery_kwh=10)
    idle = found["battery_left_unused"]
    # Gave out 1 kWh (no more than 2). Bought 3 kWh at 0.50. Held 9 kWh, so 8 unused.
    # min(8, 3) x 0.35 = 1.05 a day.
    assert idle.yearly == yearly(1.05)
    assert idle.title == "The battery sat unused while power was dear"
    assert idle.detail == (
        "On 7 of 7 days the battery gave out no more than 2.0 kWh while the house "
        "bought power above the cheapest rate. Using 21 kWh of it is worth about "
        "{money} a year."
    )
    assert idle.action == "Check the battery reserve and the battery mode."


def test_battery_left_unused_is_capped_by_what_it_held() -> None:
    low = {**IDLE_DAY, 14: {"soc": 20.0}}  # held 2 kWh, gave out 1: 1 kWh unused
    idle = find(history(7, low), has_battery=True, battery_kwh=10)
    assert idle["battery_left_unused"].yearly == yearly(0.35)
    unread = {**IDLE_DAY, 14: {}}  # never read: taken as full, 9 kWh unused
    idle = find(history(7, unread), has_battery=True, battery_kwh=10)
    assert idle["battery_left_unused"].yearly == yearly(1.05)


@pytest.mark.parametrize(
    ("day", "options"),
    [
        ({**IDLE_DAY, 20: {"batt_out": 2.5}}, {"battery_kwh": 10}),  # used enough
        ({**IDLE_DAY, 18: {"grid_in": 2}}, {"battery_kwh": 10}),  # bought only 2
        ({**IDLE_DAY, 14: {"soc": 10.0}}, {"battery_kwh": 10}),  # nothing left
        (IDLE_DAY, {"battery_kwh": 0}),  # size unknown
        (IDLE_DAY, {"has_battery": False, "battery_kwh": 10}),
    ],
)
def test_battery_left_unused_refusals(day, options) -> None:
    options.setdefault("has_battery", True)
    assert "battery_left_unused" not in find(history(7, day), **options)


def test_a_well_run_house_gets_nothing() -> None:
    day = {h: {"grid_in": 0.5, "load": 0.5} for h in range(6)}
    day[2] = {"ev": 7, "grid_in": 7.5, "load": 7.5, "batt_in": 0}
    day.update({h: {"batt_out": 1, "load": 1} for h in range(15, 21)})
    assert (
        insights(history(28, day), TOU, clock, has_battery=True, battery_kwh=10) == []
    )


def test_order_limit_and_small_findings() -> None:
    day = {
        18: {"ev": 4, "flex": 1, "grid_in": 6, "load": 6},
        19: {"grid_in": 2, "load": 2},
    }
    rows = history(7, day)
    # Car 4 x 0.35 = 1.40, house 3 x 0.35 = 1.05, loads 1 x 0.35 = 0.35 a day.
    keys = [i.key for i in insights(rows, TOU, clock, has_battery=False)]
    assert keys == ["car_on_dear_power", "peak_share", "flex_on_dear_power"]
    top = insights(rows, TOU, clock, has_battery=False, limit=1)
    assert [i.key for i in top] == ["car_on_dear_power"]
    assert insights(rows, TOU, clock, has_battery=False, limit=0) == []
    # 0.05 kWh x 0.35 = 0.0175 a day, about 6 a year: under 20, dropped.
    tiny = history(7, {18: {"ev": 0.05, "grid_in": 0.05}})
    assert insights(tiny, TOU, clock, has_battery=False) == []


def test_under_seven_complete_days_gives_nothing() -> None:
    day = {18: {"ev": 7, "grid_in": 7}}
    assert insights(history(6, day), TOU, clock, has_battery=False) == []
    short = history(7, day)
    # Day 7 keeps only 19 of its hours, too few to count.
    rows = [r for r in short if not (clock(r.ts).day == 7 and clock(r.ts).hour > 18)]
    assert insights(rows, TOU, clock, has_battery=False) == []
    assert insights([], TOU, clock, has_battery=False) == []


def test_incomplete_rows_are_ignored() -> None:
    day = {18: {"ev": 7, "grid_in": 7}}
    rows = history(7, day)
    base = insights(rows, TOU, clock, has_battery=False)
    # Hour 17 of every day is now half measured and carries a large car charge.
    noisy = [
        HourRow(ts=r.ts, seconds=1800, ev=50, grid_in=50)
        if clock(r.ts).hour == 17
        else r
        for r in rows
    ]
    assert insights(noisy, TOU, clock, has_battery=False) == base
    assert insights(rows + rows, TOU, clock, has_battery=False) == base
    half = history(7, day, seconds=1800)
    assert insights(half, TOU, clock, has_battery=False) == []


def test_only_the_last_days_count() -> None:
    old = history(14, {18: {"ev": 7, "grid_in": 7}})
    recent = history(7, first=14)
    assert insights(old + recent, TOU, clock, has_battery=False, days=7) == []
    rows = history(40, {18: {"ev": 7, "grid_in": 7}})
    (car,) = insights(rows, TOU, clock, has_battery=False)
    assert car.days == 28
    assert "in four weeks" in car.detail
    assert car.yearly == yearly(2.45)


def test_every_sentence_reads_plainly() -> None:
    scenes = [
        find(history(7, {18: {"ev": 3, "flex": 4, "grid_in": 5}})),
        find(history(7, SUN_DAY)),
        find(
            history(7, {**SUN_DAY, 10: {"batt_in": 9}}),
            has_battery=True,
            battery_kwh=10,
        ),
        find(history(7, IDLE_DAY), has_battery=True, battery_kwh=10),
    ]
    seen = {key for scene in scenes for key in scene}
    assert seen == {
        "car_on_dear_power",
        "flex_on_dear_power",
        "sun_sold_then_bought",
        "peak_share",
        "battery_left_unused",
    }
    for scene in scenes:
        for item in scene.values():
            assert "{money}" in item.detail
            assert "A$12" in item.detail.format(money="A$12")
            assert not item.title.endswith(".")
            assert item.action.endswith(".")
            for text in (item.title, item.detail, item.action):
                assert "!" not in text
                assert "—" not in text
                assert "$" not in text
                assert "please" not in text.lower()
                assert not HYPE.search(text)


def test_numbers_are_said_plainly() -> None:
    assert _kwh(4.54) == "4.5 kWh"
    assert _kwh(41.4) == "41 kWh"
    assert _span(7) == "in one week"
    assert _span(14) == "in two weeks"
    assert _span(10) == "in 10 days"
    assert _span(70) == "in 70 days"
