# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Pool pump: how long to filter today, from the water temperature."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil, floor, isfinite
from typing import Any

from .ewma import saved_number

# Share of the owner's daily minutes at each water temperature in °C, straight
# lines between. Warm water needs much more filtering than cold.
CURVE = ((10.0, 0.5), (16.0, 0.75), (24.0, 1.0), (27.0, 1.5), (30.0, 2.0))
SETTLE_S = 300.0  # five minutes of flow before water in the pipe is pool water
MAX_GAP_S = 180.0  # longer than this between readings and the pump may have stopped
LOWEST_C = 0.0  # colder or hotter than this is a broken probe, not a pool
HIGHEST_C = 45.0
KEEP_DAYS = 3  # older readings say too little about the water today
STEP_MIN = 5  # minutes are rounded to this, a number the owner would set
MOST_MIN = 1380  # 23 hours: the pump is never asked to run round the clock


def factor(temp_c: float) -> float:
    """Share of the owner's daily minutes the water needs at this temperature."""
    if not isfinite(temp_c):
        return 1.0
    low_t, low_f = CURVE[0]
    if temp_c <= low_t:
        return low_f
    for high_t, high_f in CURVE[1:]:
        if temp_c <= high_t:
            return low_f + (high_f - low_f) * (temp_c - low_t) / (high_t - low_t)
        low_t, low_f = high_t, high_f
    return low_f


@dataclass
class PoolNeed:
    """The water temperature in use, and the pump minutes it calls for.

    A probe in the pipe reads the pool only while water moves, so a reading
    counts after the pump has run for 5 minutes without a break. A probe in the
    pool itself is fed `running=True` always.
    """

    days: dict[date, float] = field(default_factory=dict)  # warmest good reading
    day: date | None = None  # the newest day seen
    flowing_since: float | None = None  # not saved: a restart waits 5 minutes again
    last_ts: float | None = None

    def read(
        self, ts: float, day: date, temp_c: float | None, *, running: bool
    ) -> None:
        """Feed one reading of the probe and the pump."""
        if not isfinite(ts):
            return
        previous, self.last_ts = self.last_ts, ts
        # After a restart or a clock that was set back, a day to come is a wrong day.
        back = previous is None or ts < previous
        if self.day is None or day > self.day or back:
            self.day = day
            self._trim()
        if not running:
            self.flowing_since = None
            return
        steady = previous is not None and 0 <= ts - previous <= MAX_GAP_S
        if self.flowing_since is None or not steady:
            self.flowing_since = ts
        if temp_c is None or ts - self.flowing_since < SETTLE_S:
            return
        if not isfinite(temp_c) or not LOWEST_C <= temp_c <= HIGHEST_C:
            return
        self.days[day] = max(self.days.get(day, temp_c), temp_c)
        self._trim()

    def _trim(self) -> None:
        newest = self.day
        if newest is None:
            return
        self.days = {
            d: t for d, t in self.days.items() if 0 <= (newest - d).days < KEEP_DAYS
        }

    def _water(self, day: date) -> float | None:
        near = [self.days[d] for d in (day, day - timedelta(days=1)) if d in self.days]
        if near:
            return max(near)
        # Nothing today or yesterday: the day before is the last that still counts.
        return self.days.get(day - timedelta(days=KEEP_DAYS - 1))

    @property
    def water(self) -> float | None:
        """The water temperature in use, in °C, or None when it is not known."""
        return None if self.day is None else self._water(self.day)

    def minutes(self, base: int, day: date) -> int:
        """Pump minutes for the day: the owner's base, scaled by the water."""
        water = self._water(day)
        if water is None or base <= 0:
            return base
        rounded = floor(base * factor(water) / STEP_MIN + 0.5) * STEP_MIN
        least = ceil(base / 2)
        most = min(2 * base, MOST_MIN)
        return int(min(max(rounded, least), most))

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "days": {d.isoformat(): t for d, t in self.days.items()},
            "day": None if self.day is None else self.day.isoformat(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state, dropping anything malformed."""
        if not isinstance(data, dict):
            return
        self.day = _saved_day(data.get("day"))
        saved = data.get("days")
        days: dict[date, float] = {}
        for key, value in saved.items() if isinstance(saved, dict) else ():
            day = _saved_day(key)
            temp = saved_number(value, float("nan"))
            if day is not None and LOWEST_C <= temp <= HIGHEST_C:
                days[day] = temp
        self.days = days
        if days and (self.day is None or max(days) > self.day):
            self.day = max(days)
        self._trim()


def _saved_day(value: Any) -> date | None:
    """A date read back from storage, or None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
