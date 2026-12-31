# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A year against the one before, and what the rest of it may bring.

Only a day that was measured this year and on the same date last year is compared.

The rest of the year starts from what the same months measured last year. The range
around it comes from how far months of this home have differed from the same month a
year before. It is not a probability: a year can fall outside it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

from .daybook import Day, DayBook

QUANTITIES = ("bought", "sold", "used", "solar", "paid", "saved")
AHEAD = ("bought", "sold", "used", "solar", "paid")  # what gets a range
MONTH_DAYS = 20  # measured days before a month speaks for itself
MIN_MONTHS = 3  # months set against the year before, before there is a range

LAST_YEAR = "last_year_months"
CHANGE = "too_few_months"


@dataclass(frozen=True)
class Range:
    """What the rest of the year may bring of one quantity."""

    low: float
    as_last_year: float
    high: float


@dataclass(frozen=True)
class YearView:
    """The year so far against the one before, and the rest of it."""

    year: int
    days: int  # compared days
    this_year: dict[str, float]
    last_year: dict[str, float]
    days_left: int  # from today to the end of the year
    rest: dict[str, Range] = field(default_factory=dict)  # empty without a range
    why_no_range: str | None = None
    months_missing: tuple[int, ...] = ()  # of last year, 1 for January
    months_compared: int = 0


def _year_before(day: date) -> date | None:
    """The same date a year before. 29 February has none."""
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return None


def _full(book: DayBook, day: date | None) -> Day | None:
    line = None if day is None else book.days.get(day)
    return line if line is not None and line.full else None


def _span(first: date, end: date) -> Iterable[date]:
    return (first + timedelta(days=n) for n in range((end - first).days))


def _pairs(book: DayBook, first: date, end: date) -> list[tuple[Day, Day]]:
    """Pair each day with the same date a year before, where both were measured."""
    found = []
    for day in _span(first, end):
        new, old = _full(book, day), _full(book, _year_before(day))
        if new is not None and old is not None:
            found.append((new, old))
    return found


def _sum(lines: Iterable[Day], name: str) -> float:
    return float(sum(getattr(line, name) for line in lines))


def _changes(book: DayBook, today: date) -> list[dict[str, float]]:
    """How much a day differed from a year before, for each recent month."""
    found = []
    first = today.replace(day=1)
    end = today
    for _ in range(13):  # the month that runs and the twelve before it
        pairs = _pairs(book, first, end)
        if len(pairs) >= MONTH_DAYS:
            found.append(
                {
                    name: (
                        _sum((new for new, _ in pairs), name)
                        - _sum((old for _, old in pairs), name)
                    )
                    / len(pairs)
                    for name in AHEAD
                }
            )
        end, first = first, (first - timedelta(days=1)).replace(day=1)
    return found


def year_view(book: DayBook, today: date) -> YearView:
    """Compare the days up to yesterday, and look ahead to 31 December."""
    pairs = _pairs(book, date(today.year, 1, 1), today)
    this_year = {n: _sum((new for new, _ in pairs), n) for n in QUANTITIES}
    last_year = {n: _sum((old for _, old in pairs), n) for n in QUANTITIES}

    ahead: dict[int, int] = {}  # days still to come in each month
    for day in _span(today, date(today.year + 1, 1, 1)):
        ahead[day.month] = ahead.get(day.month, 0) + 1
    base = dict.fromkeys(AHEAD, 0.0)
    missing = []
    for month, count in ahead.items():
        first = date(today.year - 1, month, 1)
        after = (first + timedelta(days=31)).replace(day=1)
        lines = [line for d in _span(first, after) if (line := _full(book, d))]
        if len(lines) < MONTH_DAYS:
            missing.append(month)
            continue
        for name in AHEAD:
            base[name] += _sum(lines, name) / len(lines) * count

    changes = _changes(book, today)
    left = sum(ahead.values())
    why = LAST_YEAR if missing else CHANGE if len(changes) < MIN_MONTHS else None
    rest = {}
    if why is None:
        for name in AHEAD:
            differed = [0.0, *(change[name] for change in changes)]
            low = base[name] + min(differed) * left
            high = base[name] + max(differed) * left
            if name != "paid":  # energy cannot go below nothing
                low = max(low, 0.0)
            rest[name] = Range(low, base[name], high)
    return YearView(
        year=today.year,
        days=len(pairs),
        this_year=this_year,
        last_year=last_year,
        days_left=left,
        rest=rest,
        why_no_range=why,
        months_missing=tuple(missing),
        months_compared=len(changes),
    )
