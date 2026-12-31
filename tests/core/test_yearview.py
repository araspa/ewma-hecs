# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""This year against last year, by hand arithmetic."""

from datetime import date, timedelta

import pytest

from custom_components.hecs.core.daybook import Day, DayBook
from custom_components.hecs.core.yearview import Range, year_view


def line(bought, paid=None, full=1):
    paid = bought * 0.3 if paid is None else paid
    return Day(86400, full, bought, 1, bought + 4, 5, paid, 1.0, 0.0)


def fill(book, first, end, bought):
    for n in range((end - first).days):
        book.days[first + timedelta(days=n)] = line(bought)


def test_only_days_that_both_years_measured_are_compared():
    book = DayBook()
    fill(book, date(2025, 1, 1), date(2025, 1, 11), 10)
    fill(book, date(2026, 1, 1), date(2026, 1, 21), 8)
    del book.days[date(2025, 1, 2)]  # a gap last year
    book.days[date(2026, 1, 3)] = line(8, full=0)  # part read this year
    view = year_view(book, date(2026, 2, 1))
    assert view.days == 8
    assert view.this_year["bought"] == 64
    assert view.last_year["bought"] == 80
    assert view.this_year["paid"] == pytest.approx(19.2)
    assert view.this_year["solar"] == 40


def test_the_leap_day_has_no_partner():
    book = DayBook()
    fill(book, date(2027, 1, 1), date(2028, 3, 2), 10)
    # 31 days of January, 28 of February and 1 March.
    assert year_view(book, date(2028, 3, 2)).days == 60


def test_no_range_without_last_year():
    book = DayBook()
    fill(book, date(2026, 1, 1), date(2026, 7, 1), 10)
    view = year_view(book, date(2026, 7, 1))
    assert (view.days, view.rest, view.why_no_range) == (0, {}, "last_year_months")
    assert view.months_missing == (7, 8, 9, 10, 11, 12)
    assert view.days_left == 184


def test_no_range_before_three_months_have_been_compared():
    book = DayBook()
    fill(book, date(2025, 1, 1), date(2025, 12, 31), 10)
    fill(book, date(2026, 1, 1), date(2026, 3, 1), 10)
    view = year_view(book, date(2026, 3, 1))
    assert (view.months_compared, view.why_no_range) == (2, "too_few_months")


def test_the_range_by_hand():
    book = DayBook()
    fill(book, date(2025, 1, 1), date(2026, 1, 1), 10)
    fill(book, date(2026, 1, 1), date(2026, 2, 1), 9)  # 1 less a day
    fill(book, date(2026, 2, 1), date(2026, 3, 1), 10)
    fill(book, date(2026, 3, 1), date(2026, 4, 1), 12)  # 2 more a day
    view = year_view(book, date(2026, 4, 1))
    assert view.why_no_range is None
    assert view.days_left == 275
    assert view.rest["bought"] == Range(2475, 2750, 3300)
    assert view.rest["paid"].low == pytest.approx(2750 * 0.3 - 0.3 * 275)
    assert view.rest["sold"] == Range(275, 275, 275)


def test_an_empty_book():
    view = year_view(DayBook(), date(2026, 12, 31))
    assert (view.days, view.days_left, view.months_missing) == (0, 1, (12,))
