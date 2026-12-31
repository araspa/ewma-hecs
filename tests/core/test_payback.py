# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The days written down, and how far solar and a battery have paid off."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.daybook import KEEP_DAYS, Day, DayBook
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.payback import (
    BATTERY,
    BOTH,
    SOLAR,
    Item,
    items,
    payback,
)
from custom_components.hecs.core.tariff import Tariff

PLAN = Tariff("flat", 0.30, export_rate=0.05, supply_per_day=1.0)
SYDNEY = ZoneInfo("Australia/Sydney")


def utc(ts):
    return datetime.fromtimestamp(ts, UTC)


def sydney(ts):
    return datetime.fromtimestamp(ts, SYDNEY)


def hours(day, zone=UTC, count=None):
    """Every hour of a local day: 1 kWh used, 6 sunny hours that make 3 kWh."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=zone).timestamp())
    after = day + timedelta(days=1)
    end = int(datetime(after.year, after.month, after.day, tzinfo=zone).timestamp())
    found = []
    for n, ts in enumerate(range(start, end, 3600)):
        if 9 <= n < 15:
            row = HourRow(ts, pv=3, load=1, grid_out=2, credit=0.10, seconds=3600)
        else:
            row = HourRow(ts, load=1, grid_in=1, cost=0.30, seconds=3600)
        found.append(row)
    return found[:count]


def book(start, days, saved=2.0, battery=0.5):
    """Whole days that each saved the same."""
    made = DayBook()
    for n in range(days):
        made.days[start + timedelta(days=n)] = Day(
            86400, 1, 1, 0, 2, 1, 0.3, saved, battery
        )
    return made


def test_one_day_by_hand():
    made = DayBook()
    day = date(2026, 3, 2)
    assert made.update(hours(day), PLAN, utc, date(2026, 3, 3))
    # Bought 18 kWh for 5.40, sold 12 for 0.60. Without solar 24 kWh cost 7.20.
    assert made.days[day] == Day(86400, 1, 18, 12, 24, 18, 4.8, 2.4, 0)


def test_the_battery_part_is_what_the_battery_saved():
    row = HourRow(0, load=1, batt_out=1, seconds=3600)
    made = DayBook()
    made.update([row], PLAN, utc, date(1970, 1, 2))
    line = made.days[date(1970, 1, 1)]
    assert line.saved == pytest.approx(0.30)
    assert line.battery == pytest.approx(0.30)


def test_today_is_not_written_down():
    made = DayBook()
    assert not made.update(hours(date(2026, 3, 2)), PLAN, utc, date(2026, 3, 2))
    assert made.days == {}


@pytest.mark.parametrize(
    ("day", "count", "full"),
    [
        (date(2026, 10, 4), 22, 1),  # 23 hours when the clocks go forward
        (date(2026, 4, 5), 23, 0),  # 25 hours when they go back
        (date(2026, 4, 5), 24, 1),
    ],
)
def test_a_day_with_a_clock_change(day, count, full):
    made = DayBook()
    made.update(hours(day, SYDNEY, count), PLAN, sydney, day + timedelta(days=1))
    assert made.days[day].full == full
    assert made.days[day].seconds == count * 3600


def test_a_booked_day_keeps_its_money_until_more_of_it_is_read():
    made = DayBook()
    day, after = date(2026, 3, 2), date(2026, 3, 3)
    made.update(hours(day, count=12), PLAN, utc, after)
    first = made.days[day]
    assert first.full == 0
    dearer = Tariff("new", 0.60, export_rate=0.05)
    assert not made.update(hours(day, count=12), dearer, utc, after)
    assert made.days[day] == first
    assert made.update(hours(day), PLAN, utc, after)
    assert made.days[day].full == 1


def test_old_days_are_folded_into_months_and_not_read_again():
    made = book(date(2024, 1, 1), KEEP_DAYS + 31)
    made.update([], PLAN, utc, date(2027, 1, 1))
    assert len(made.days) == KEEP_DAYS
    month = made.months["2024-01"]
    assert (month.first, month.full, month.saved, month.battery) == (
        "2024-01-01",
        31,
        62.0,
        15.5,
    )
    assert made.first == date(2024, 1, 1)
    assert not made.update(hours(date(2024, 1, 5)), PLAN, utc, date(2027, 1, 1))
    found = payback(Item(BOTH, 10_000, date(2024, 1, 1)), made, date(2026, 4, 13))
    assert found.saved == pytest.approx(2.0 * (KEEP_DAYS + 31))
    # A month that began before the start day is left out whole.
    later = payback(Item(BOTH, 10_000, date(2024, 1, 2)), made, date(2026, 4, 13))
    assert later.saved == pytest.approx(2.0 * KEEP_DAYS)


def test_the_book_comes_back_after_a_restart():
    made = book(date(2024, 1, 1), KEEP_DAYS + 3)
    made.update([], PLAN, utc, date(2027, 1, 1))
    again = DayBook()
    again.load(made.dump())
    assert (again.days, again.months) == (made.days, made.months)


def test_a_damaged_book_is_skipped_piece_by_piece():
    good = [86400, 1, 1, 0, 2, 1, 0.3, 2.0, 0.5]
    made = DayBook()
    for data in (None, [], "x", {"days": [], "months": 5}):
        made.load(data)
    assert (made.days, made.months) == ({}, {})
    made.load(
        {
            "days": {
                "2026-01-01": [*good, "added later"],
                "2026-01-02": good[:-1],
                "2026-01-03": [*good[:-1], float("nan")],
                "2026-01-04": [-1, *good[1:]],
                "not a day": good,
                "2026-01-05": None,
            },
            "months": {
                "2025-01": ["2025-01-03", 20, 40.0, 10.0],
                "2025-02": ["2025-03-01", 20, 40.0, 10.0],
                "2025-03": [None, 20, 40.0, 10.0],
                "2025-04": [],
            },
        }
    )
    assert list(made.days) == [date(2026, 1, 1)]
    assert list(made.months) == ["2025-01"]


def test_solar_and_battery_each_count_their_own_part():
    made = book(date(2026, 1, 1), 100)
    today = date(2026, 4, 11)
    solar = payback(Item(SOLAR, 1000, date(2026, 1, 1)), made, today)
    battery = payback(Item(BATTERY, 100, date(2026, 1, 1)), made, today)
    both = payback(Item(BOTH, 1000, date(2026, 1, 1)), made, today)
    assert (solar.saved, battery.saved, both.saved) == (150.0, 50.0, 200.0)
    assert (solar.share, battery.share, both.share) == (15.0, 50.0, 20.0)
    assert both.left == 800.0
    # 800 to go at 2 a day is 400 days from 11 April 2026.
    assert both.month == "2027-05"
    # 50 to go at 0.5 a day is 100 days.
    assert battery.month == "2026-07"


def test_no_month_is_named_before_ninety_measured_days():
    item = Item(BOTH, 1000, date(2026, 1, 1))
    short = payback(item, book(date(2026, 1, 1), 89), date(2026, 3, 31))
    assert (short.month, short.why_no_month, short.days_needed) == (
        None,
        "too_little_data",
        1,
    )
    assert payback(item, book(date(2026, 1, 1), 90), date(2026, 4, 1)).month


@pytest.mark.parametrize(("cost", "month"), [(238, "2026-04"), (239, "2026-05")])
def test_a_month_never_measured_counts_like_the_weakest_one(cost, month):
    made = book(date(2026, 1, 1), 59, saved=3.0)
    made.days |= book(date(2026, 3, 1), 31, saved=1.0).days
    # 208 saved. April was never measured, so it counts as March, at 1 a day.
    found = payback(Item(BOTH, cost, date(2026, 1, 1)), made, date(2026, 4, 1))
    assert (found.saved, found.months_measured, found.month) == (208.0, 3, month)


@pytest.mark.parametrize(("left", "month"), [(29, "2028-02"), (30, "2028-03")])
def test_a_leap_year_february_has_29_days(left, month):
    made = book(date(2027, 2, 1), 365, saved=1.0)
    item = Item(BOTH, 365 + left, date(2027, 2, 1))
    found = payback(item, made, date(2028, 2, 1))
    assert (found.months_measured, found.month) == (12, month)


def test_part_measured_days_add_up_but_are_shown_as_not_measured():
    made = book(date(2026, 1, 1), 10)
    made.days[date(2026, 1, 12)] = Day(3600, 0, 1, 0, 1, 0, 0.3, 5.0, 0)
    found = payback(Item(BOTH, 100, date(2026, 1, 1)), made, date(2026, 1, 21))
    assert found.saved == 25.0
    assert (found.days_measured, found.days_not_measured) == (10, 10)


def test_saved_before_counts_only_for_a_start_before_hecs():
    made = book(date(2026, 1, 1), 10)
    today = date(2026, 1, 11)
    old = payback(Item(BOTH, 100, date(2025, 1, 1), 30), made, today)
    assert (old.saved, old.saved_before) == (50.0, 30)
    new = payback(Item(BOTH, 100, date(2026, 1, 1), 30), made, today)
    assert (new.saved, new.saved_before) == (20.0, 0.0)
    nothing = payback(Item(BOTH, 100, date(2025, 1, 1), 30), DayBook(), today)
    assert nothing.saved == 30
    assert payback(Item(BOTH, 100, date(2025, 1, 1)), DayBook(), today).saved is None


def test_a_loss_names_no_month():
    made = book(date(2026, 1, 1), 100, saved=-1.0, battery=-1.0)
    found = payback(Item(BATTERY, 100, date(2026, 1, 1)), made, date(2026, 4, 11))
    assert (found.saved, found.share, found.left) == (-100.0, 0.0, 200.0)
    assert (found.month, found.why_no_month) == (None, "no_saving")


def test_paid_off_and_too_far_away():
    made = book(date(2026, 1, 1), 100)
    today = date(2026, 4, 11)
    done = payback(Item(BOTH, 150, date(2026, 1, 1)), made, today)
    assert (done.share, done.left, done.paid_off) == (100.0, 0.0, True)
    assert done.why_no_month == "paid_off"
    far = payback(Item(BOTH, 1_000_000, date(2026, 1, 1)), made, today)
    assert (far.month, far.why_no_month) == (None, "too_far")


def test_large_money_such_as_yen():
    made = book(date(2026, 1, 1), 100, saved=400.0)
    item = Item(BOTH, 2_000_000, date(2026, 1, 1))
    found = payback(item, made, date(2026, 4, 11))
    assert (found.saved, found.share) == (40_000.0, 2.0)
    # 1 960 000 at 400 a day is 4900 days.
    assert found.month == "2039-09"


def test_what_the_owner_typed():
    options = {
        "solar_cost": 5000,
        "solar_since": "2024-03-01",
        "solar_saved": 100,
        "battery_cost": 8000,
        "battery_since": "2025-06-01",
    }
    assert items(options, solar=True, battery=True) == [
        Item(SOLAR, 5000, date(2024, 3, 1), 100),
        Item(BATTERY, 8000, date(2025, 6, 1)),
    ]
    assert [i.key for i in items(options, solar=True, battery=False)] == [SOLAR]
    one = options | {"both_cost": 12000, "battery_saved": 50}
    assert items(one, solar=True, battery=True) == [
        Item(BOTH, 12000, date(2024, 3, 1), 150)
    ]
    for bad in (
        {},
        {"solar_cost": 5000},
        {"solar_cost": "much", "solar_since": "2024-03-01"},
        {"solar_cost": -1, "solar_since": "2024-03-01"},
        {"solar_cost": 5000, "solar_since": "soon"},
        {"solar_cost": 5000, "solar_since": 20240301},
        {"both_cost": 5000},
    ):
        assert items(bad, solar=True, battery=True) == []
