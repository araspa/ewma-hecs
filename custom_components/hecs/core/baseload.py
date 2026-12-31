# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the house uses when nobody is using anything.

The lowest steady use in the small hours: fridges, standby, routers, pool
chlorinators left on. It runs every hour of the year, so it is often the largest
single cost in the house, and a rise in it is an early sign of a fault.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from math import isfinite
from statistics import median
from typing import Any

from .ewma import saved_number

# 01:00 to 05:00 local: the house is asleep and the sun is down all year. An owner
# whose night is busy can choose other hours.
NIGHT_HOURS = (1, 2, 3, 4)
# Fewer hours than this and one odd reading could set the whole night.
MIN_HOURS = 3
# Five weeks: the recent week plus the three before it, with room to spare.
KEEP_NIGHTS = 35
# The recent week that sets the figure.
RECENT = 7
# The three weeks before it that the recent week is compared with.
BEFORE = 21
# A week can miss a night or two and still say something.
MIN_NIGHTS = 3
MIN_COMPARE = 5
# Report in steps a person can read without false precision.
ROUND_W = 5
# A rise this large, and this many watts, is worth telling someone about.
RISE_FRACTION = 0.20
RISE_W = 30.0
# Lets a rise of exactly 20 % or 30 W count despite rounding in the sums.
EPSILON = 1e-9
# Hours in a year, over 1000 to turn watts into kWh.
YEAR_KWH_PER_W = 8.76
# Nights that are all older than this say nothing about the house of today.
MAX_AGE_DAYS = 14
# Open nights that were never closed are dropped beyond this many.
MAX_OPEN = 7


def _fine(kw: Any) -> bool:
    return (
        not isinstance(kw, bool)
        and isinstance(kw, int | float)
        and isfinite(kw)
        and kw >= 0
    )


def _day(text: Any) -> date | None:
    if not isinstance(text, str):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _rows(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


@dataclass
class Baseload:
    """The always-on use of the house, learned from the small hours."""

    nights: dict[date, float] = field(default_factory=dict)  # kW per finished night
    hours: dict[date, dict[int, float]] = field(default_factory=dict)  # open nights
    night_hours: tuple[int, ...] = NIGHT_HOURS  # in order, all of one day

    def _night_hour(self, hour: Any) -> bool:
        whole = isinstance(hour, int) and not isinstance(hour, bool)
        return whole and hour in self.night_hours

    def add(self, day: date, hour: int, kw: float) -> None:
        """One hour's average house use, cars and controlled loads already taken off."""
        if not self._night_hour(hour) or not _fine(kw) or day in self.nights:
            return
        self.hours.setdefault(day, {})[hour] = float(kw)
        for old in sorted(self.hours)[:-MAX_OPEN]:
            del self.hours[old]

    def drop(self, day: date) -> bool:
        """Forget one night. Returns whether it was a finished one."""
        self.hours.pop(day, None)
        return self.nights.pop(day, None) is not None

    def close(self, day: date) -> None:
        """The night of `day` is finished. Any earlier open night is finished too."""
        for open_day in sorted(d for d in self.hours if d <= day):
            seen = sorted(self.hours.pop(open_day).values())
            if len(seen) >= MIN_HOURS:
                # The second lowest, so one odd low hour cannot set the night.
                self.nights[open_day] = seen[1]
        for old in sorted(self.nights)[:-KEEP_NIGHTS]:
            del self.nights[old]

    def forget_old(self, today: date) -> bool:
        """Drop the nights once even the newest is too old. True when it did so.

        Kept, they would pass for today's house as soon as one new night came.
        """
        if not self.nights or (today - max(self.nights)).days <= MAX_AGE_DAYS:
            return False
        self.nights.clear()
        return True

    def newest(self) -> date | None:
        """The last night held, finished or still open."""
        return max([*self.nights, *self.hours], default=None)

    def forget_until(self, day: date) -> None:
        """Drop every night up to and including `day`."""
        self.nights = {d: kw for d, kw in self.nights.items() if d > day}
        self.hours = {d: hours for d, hours in self.hours.items() if d > day}

    def _recent(self) -> list[float]:
        return [self.nights[d] for d in sorted(self.nights)[-RECENT:]]

    def _before(self) -> list[float]:
        return [self.nights[d] for d in sorted(self.nights)[-RECENT - BEFORE : -RECENT]]

    @property
    def watts(self) -> float | None:
        """Always-on use in watts, rounded to 5 W. None under 3 nights."""
        recent = self._recent()
        if len(recent) < MIN_NIGHTS:
            return None
        return float(round(median(recent) * 1000 / ROUND_W) * ROUND_W)

    def yearly_kwh(self) -> float | None:
        """Energy the always-on use takes in a year."""
        watts = self.watts
        return None if watts is None else watts * YEAR_KWH_PER_W

    def yearly_cost(self, rate: float) -> float | None:
        """What the always-on use costs in a year at a price per kWh."""
        kwh = self.yearly_kwh()
        if kwh is None or not isfinite(rate):
            return None
        return kwh * rate

    def _medians(self) -> tuple[float, float] | None:
        recent, before = self._recent(), self._before()
        if len(recent) < MIN_COMPARE or len(before) < MIN_COMPARE:
            return None
        return median(recent), median(before)

    @property
    def change(self) -> float | None:
        """Recent week against the three weeks before, as a fraction."""
        pair = self._medians()
        if pair is None or pair[1] <= 0:
            return None
        return (pair[0] - pair[1]) / pair[1]

    @property
    def rising(self) -> bool:
        """Up by a fifth or more, and by at least 30 W."""
        pair, change = self._medians(), self.change
        if pair is None or change is None:
            return False
        rise_w = (pair[0] - pair[1]) * 1000
        return change >= RISE_FRACTION - EPSILON and rise_w >= RISE_W - EPSILON

    def dump(self) -> dict[str, Any]:
        """State worth keeping, including a night still in progress."""
        return {
            "nights": [
                [d.isoformat(), round(kw, 4)] for d, kw in sorted(self.nights.items())
            ],
            "hours": [
                [d.isoformat(), hour, round(kw, 4)]
                for d, by_hour in sorted(self.hours.items())
                for hour, kw in sorted(by_hour.items())
            ],
        }

    def load(self, data: Any) -> None:
        """Restore saved state, skipping anything damaged."""
        if not isinstance(data, dict):
            return
        nights: dict[date, float] = {}
        for row in _rows(data.get("nights")):
            if not isinstance(row, list) or len(row) != 2:
                continue
            day, kw = _day(row[0]), saved_number(row[1], -1.0)
            if day is not None and kw >= 0:
                nights[day] = kw
        hours: dict[date, dict[int, float]] = {}
        for row in _rows(data.get("hours")):
            if not isinstance(row, list) or len(row) != 3:
                continue
            day, kw = _day(row[0]), saved_number(row[2], -1.0)
            hour = row[1]
            if day is None or kw < 0 or day in nights or not self._night_hour(hour):
                continue
            hours.setdefault(day, {})[hour] = kw
        self.nights = {d: nights[d] for d in sorted(nights)[-KEEP_NIGHTS:]}
        self.hours = {d: hours[d] for d in sorted(hours)[-MAX_OPEN:]}
