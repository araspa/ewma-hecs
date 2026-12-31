# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""One short line for each past day, kept for longer than the hours.

The hours are kept for about 400 days. To compare a day with the same day a year
later, and to add up savings over many years, each day that has ended gets one line
of totals. The oldest days are later folded into one line for each month.

The money is what `bill` gives for the hours of the day, so a saving here is the
same figure as the saving sensors show. A day keeps the money it got when it was
written down. It is only worked out again when more of the day has been read.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import astuple, dataclass, field, fields, replace
from datetime import date, datetime, time, timedelta
from math import isfinite, nan
from typing import Any

from .ewma import saved_number
from .ledger import HourRow
from .savings import bill
from .tariff import Tariff

KEEP_DAYS = 800  # last year's days, to the end of this year, and some room
KEEP_MONTHS = 480
FULL_SHARE = 0.95  # of a day's time, for the day to count as measured


@dataclass(frozen=True)
class Day:
    """Totals of one local day. Energy in kWh, money in the house's currency."""

    seconds: float  # measured
    full: float  # 1 when nearly all of the day was measured
    bought: float
    sold: float
    used: float
    solar: float
    paid: float  # bought minus sold, without the daily charge
    saved: float  # by solar and battery together
    battery: float  # the part of `saved` that the battery made


@dataclass(frozen=True)
class Month:
    """What is left of the days of a month once they are folded."""

    first: str  # the earliest day in it
    full: float  # days that were measured
    saved: float
    battery: float


def _numbers(data: Any, count: int) -> list[float] | None:
    """The first `count` saved numbers, or None. A newer HECS may have saved more."""
    if not isinstance(data, list) or len(data) < count:
        return None
    found = [saved_number(value, nan) for value in data[:count]]
    return found if all(isfinite(value) for value in found) else None


def _day(text: Any) -> date | None:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


@dataclass
class DayBook:
    """Past days, oldest first folded into months."""

    days: dict[date, Day] = field(default_factory=dict)
    months: dict[str, Month] = field(default_factory=dict)  # by "2026-03"

    @property
    def first(self) -> date | None:
        """The earliest day that anything is known about."""
        known = [date.fromisoformat(m.first) for m in self.months.values()]
        return min([*known, *self.days], default=None)

    def update(
        self,
        rows: Iterable[HourRow],
        tariff: Tariff,
        clock: Callable[[int], datetime],
        today: date,
    ) -> bool:
        """Write down the days before `today`. Returns whether anything changed."""
        found: dict[date, list[HourRow]] = {}
        for row in rows:
            found.setdefault(clock(row.ts).date(), []).append(row)
        changed = False
        oldest = min(self.days, default=None)
        for day, hours in found.items():
            if day >= today:
                continue
            old = self.days.get(day)
            folded = f"{day:%Y-%m}" in self.months
            if old is None and folded and oldest is not None and day < oldest:
                continue
            seconds = sum(min(row.seconds, 3600.0) for row in hours)
            if seconds <= 0 or (old is not None and seconds <= old.seconds + 1):
                continue
            hours.sort(key=lambda row: row.ts)
            zone = clock(hours[0].ts).tzinfo
            start, end = (
                datetime.combine(d, time(), zone).timestamp()
                for d in (day, day + timedelta(days=1))
            )
            money = bill(hours, tariff, clock)
            self.days[day] = Day(
                seconds=round(seconds, 1),
                full=float(seconds >= FULL_SHARE * (end - start)),
                bought=round(sum(row.grid_in for row in hours), 3),
                sold=round(sum(row.grid_out for row in hours), 3),
                used=round(sum(row.load for row in hours), 3),
                solar=round(sum(row.pv for row in hours), 3),
                paid=round(money.actual - money.supply, 4),
                saved=round(money.saved_total, 4),
                battery=round(money.saved_battery, 4),
            )
            changed = True
        self._fold()
        return changed

    def again(self, measured: Mapping[date, float]) -> None:
        """Write these days down again at the next update: their hours were corrected.

        `measured` holds the seconds still saved of each. A day that lost some of its
        hours since stays as it is.
        """
        for day, seconds in measured.items():
            old = self.days.get(day)
            if old is not None and seconds >= old.seconds - 1:
                self.days[day] = replace(old, seconds=0.0)

    def _fold(self) -> None:
        for day in sorted(self.days)[: max(len(self.days) - KEEP_DAYS, 0)]:
            line = self.days.pop(day)
            key = f"{day:%Y-%m}"
            old = self.months.get(key, Month(day.isoformat(), 0.0, 0.0, 0.0))
            self.months[key] = Month(
                min(old.first, day.isoformat()),
                old.full + line.full,
                round(old.saved + line.saved, 4),
                round(old.battery + line.battery, 4),
            )
        for key in sorted(self.months)[: max(len(self.months) - KEEP_MONTHS, 0)]:
            del self.months[key]

    def dump(self) -> dict[str, Any]:
        """Compact form for storage."""
        return {
            "days": {
                day.isoformat(): list(astuple(line))
                for day, line in sorted(self.days.items())
            },
            "months": {
                key: list(astuple(line)) for key, line in sorted(self.months.items())
            },
        }

    def load(self, data: Any) -> None:
        """Restore saved lines, dropping malformed ones."""
        if not isinstance(data, dict):
            return
        days, months = data.get("days"), data.get("months")
        for key, value in days.items() if isinstance(days, dict) else ():
            day = _day(key)
            numbers = _numbers(value, len(fields(Day)))
            if day is None or numbers is None or not 0 < numbers[0] <= 25 * 3600:
                continue
            self.days[day] = Day(*numbers)
        for key, value in months.items() if isinstance(months, dict) else ():
            if not isinstance(value, list) or not value:
                continue
            first = _day(value[0])
            numbers = _numbers(value[1:], len(fields(Month)) - 1)
            if first is None or numbers is None or f"{first:%Y-%m}" != key:
                continue
            self.months[key] = Month(first.isoformat(), *numbers)
