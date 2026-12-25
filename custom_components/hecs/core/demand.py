# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Demand charges: the single highest half hour of buying in a daily window.

Some network plans charge for the highest half-hour average of grid use inside a
daily window, once a month. One busy evening sets the charge for the whole month,
but once a peak is set anything under it is free. So the number to steer by is
how much can still be drawn in this half hour without raising the month's peak.

* Blocks are clock aligned in local time and count only when wholly inside the
  window and measured for most of their length.
* A gap between readings is never guessed: it is simply not measured time, and an
  average is taken over the measured time only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number
from .tariff import DAY_GROUPS

# A reading older than this does not carry on: the meter or the link was away.
GAP_S = 180.0
# A block measured for less than this share of its length is not trusted to count.
MIN_MEASURED = 0.9
# The guard lets go only once the block is clearly back under, not just under.
RELEASE = 0.9
# Updates in a row needed to switch the guard on or off, so one spike does not.
GUARD_STEPS = 2
# Headroom above this is no limit at all in a house, and keeps the number tidy.
HEADROOM_CAP = 99.0

_MONTH = re.compile(r"\d{4}-\d{2}")


@dataclass(frozen=True)
class DemandSpec:
    """What the network plan says about its demand charge."""

    rate: float  # per kW per day
    start: int  # minutes after local midnight
    end: int  # minutes after local midnight; end <= start wraps midnight
    days: str = "all"  # "all", "weekdays", "weekends"
    block_min: int = 30
    keep_under: float = 2.0  # kW: the owner's aim before any peak is set this month
    # A public holiday counts as a Sunday, as it does for prices.
    is_holiday: Callable[[date], bool] = field(
        default=lambda _: False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        """Refuse a plan that cannot be measured."""
        if self.days not in DAY_GROUPS:
            raise ValueError(f"unknown day group: {self.days}")
        if self.block_min <= 0 or 1440 % self.block_min:
            raise ValueError(f"block length must divide a day: {self.block_min}")
        if not (0 <= self.start <= 1440 and 0 <= self.end <= 1440):
            raise ValueError("window times must be minutes in a day")

    def on(self, local: datetime) -> bool:
        """Whether the window is on at this local time."""
        weekday = 6 if self.is_holiday(local.date()) else local.weekday()
        if weekday not in DAY_GROUPS[self.days]:
            return False
        minute = local.hour * 60 + local.minute
        start, end = self.start % 1440, self.end % 1440
        if start == end:
            return True
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end

    def covers_block(self, block_start: datetime) -> bool:
        """Whether a block starting here lies wholly inside the window."""
        last = block_start + timedelta(minutes=self.block_min - 1)
        return self.on(block_start) and self.on(last)

    @property
    def block_s(self) -> float:
        """Length of one block in seconds."""
        return self.block_min * 60.0


def window_slots(spec: DemandSpec, starts: Sequence[datetime]) -> list[bool]:
    """True for each slot start (local) that lies in the window."""
    return [spec.on(start) for start in starts]


def _floor(spec: DemandSpec, local: datetime) -> tuple[datetime, float]:
    """The local start of the block holding this time, and seconds into it."""
    minute = local.hour * 60 + local.minute
    back = minute % spec.block_min
    start = local.replace(second=0, microsecond=0) - timedelta(minutes=back)
    # Taking minutes off forgets which of two equal clock times this is.
    start = start.replace(fold=local.fold)
    into = back * 60 + local.second + local.microsecond / 1e6
    return start, into


def _month(local: datetime) -> str:
    return f"{local.year:04d}-{local.month:02d}"


def _reading(value: float | None) -> float | None:
    if value is None or not isfinite(value):
        return None
    return max(value, 0.0)


@dataclass
class DemandTracker:
    """Measures this month's peak block and how much may still be drawn now."""

    spec: DemandSpec
    _peak: float = field(default=0.0, init=False, repr=False)
    # Whether a block was counted this month. Without one the peak is unknown.
    _counted: bool = field(default=False, init=False, repr=False)
    _peak_month: str | None = field(default=None, init=False, repr=False)
    _start: datetime | None = field(
        default=None, init=False, repr=False
    )  # local block start
    _key: datetime | None = field(
        default=None, init=False, repr=False
    )  # same instant in UTC
    _inside: bool = field(default=False, init=False, repr=False)
    _used: float = field(
        default=0.0, init=False, repr=False
    )  # kWh measured in this block
    _measured: float = field(default=0.0, init=False, repr=False)  # seconds measured
    _into: float = field(default=0.0, init=False, repr=False)  # seconds into the block
    _last_ts: float | None = field(default=None, init=False, repr=False)
    _last_kw: float | None = field(default=None, init=False, repr=False)
    _guard: bool = field(default=False, init=False, repr=False)
    _over: int = field(default=0, init=False, repr=False)
    _under: int = field(default=0, init=False, repr=False)
    _saved: tuple[datetime, float, float] | None = field(
        default=None, init=False, repr=False
    )

    def update(
        self, ts: float, local: datetime, grid_in: float | None
    ) -> tuple[str, float | None] | None:
        """Feed one reading of power bought from the grid, in kW.

        Returns the month that ended with this reading and its peak, if one did.
        The peak is None when not one block of that month was measured.
        """
        kw = _reading(grid_in)
        start, into = _floor(self.spec, local)
        key = start.astimezone(UTC)
        step = self._step(ts)
        if key != self._key:
            if step is not None:
                self._add(max(step - into, 0.0))
            self._finish()
            self._begin(start, key)
            if step is not None:
                self._add(min(into, step))
        elif step is not None:
            self._add(step)
        ended = self._roll_month(_month(local))
        self._into = into
        self._last_ts, self._last_kw = ts, kw
        self._watch()
        return ended

    def _step(self, ts: float) -> float | None:
        """Seconds since the last reading, when that reading may carry on."""
        if self._last_ts is None or self._last_kw is None:
            return None
        step = ts - self._last_ts
        return step if 0 < step <= GAP_S else None

    def _add(self, seconds: float) -> None:
        if seconds <= 0 or self._last_kw is None:
            return
        self._used += self._last_kw * seconds / 3600
        self._measured = min(self._measured + seconds, self.spec.block_s)

    def _finish(self) -> None:
        """Close the running block and count it when it qualifies."""
        if self._start is None or not self._inside:
            return
        self._count(self._used, self._measured)

    def _count(self, used: float, measured: float) -> None:
        """Count a finished block when most of it was measured."""
        if measured < MIN_MEASURED * self.spec.block_s:
            return
        # The month rolls only after this, so a block from last month that
        # finishes after midnight on the 1st counts towards last month.
        # The average is over the measured time: the rest is unknown, not nothing.
        self._peak = max(self._peak, used / (measured / 3600))
        self._counted = True

    def _begin(self, start: datetime, key: datetime) -> None:
        self._start, self._key = start, key
        self._inside = self.spec.covers_block(start)
        self._used = self._measured = 0.0
        self._guard, self._over, self._under = False, 0, 0
        saved, self._saved = self._saved, None
        if saved is None:
            return
        block, used, measured = saved
        # Only the very block that was running before a restart is picked up again.
        if block == key:
            self._used, self._measured = used, measured
        # One that ended meanwhile is closed as it was.
        elif block < key and self.spec.covers_block(block.astimezone(start.tzinfo)):
            self._count(used, measured)

    def _roll_month(self, month: str) -> tuple[str, float | None] | None:
        if self._peak_month == month:
            return None
        last = self._peak_month
        ended = None if last is None else (last, self.measured_peak)
        self._peak, self._peak_month, self._counted = 0.0, month, False
        return ended

    def _watch(self) -> None:
        """Move the guard on two updates in a row, either way."""
        if not self._inside:
            self._guard, self._over, self._under = False, 0, 0
            return
        if self._last_kw is None:
            return  # an unknown reading is no reason to switch either way
        projected, limit = self.projected, self.limit
        if projected > limit:
            self._over, self._under = self._over + 1, 0
        elif projected <= RELEASE * limit:
            self._over, self._under = 0, self._under + 1
        else:
            self._over = self._under = 0
        if self._over >= GUARD_STEPS:
            self._guard = True
        elif self._under >= GUARD_STEPS:
            self._guard = False

    @property
    def _hours(self) -> float:
        return self.spec.block_s / 3600

    @property
    def _left(self) -> float:
        return self.spec.block_s - self._into

    @property
    def _known(self) -> float:
        """Hours of the running block measured so far or still to come."""
        return (self._measured + self._left) / 3600

    @property
    def peak(self) -> float:
        """kW, the highest finished block this month so far."""
        return self._peak

    @property
    def measured_peak(self) -> float | None:
        """The same, or None before one block of this month was measured."""
        return self._peak if self._counted else None

    @property
    def block_known(self) -> bool:
        """Whether there was any reading in the running block, or one that carries on."""
        return self._measured > 0 or self._last_kw is not None

    @property
    def block(self) -> float:
        """Average kW of the running block if it stopped drawing now."""
        return self._used / self._hours if self._start is not None else 0.0

    @property
    def projected(self) -> float:
        """Average kW the running block ends at if the last reading carries on."""
        if self._start is None or self._last_kw is None:
            return self.block
        return (self._used + self._last_kw * self._left / 3600) / self._known

    @property
    def limit(self) -> float:
        """Highest kW the block should average: the month's peak or the owner's aim."""
        return max(self._peak, self.spec.keep_under)

    def limit_at(self, local: datetime) -> float:
        """The limit at a local time: another month than this one has no peak yet."""
        peak = self._peak if _month(local) == self._peak_month else 0.0
        return max(peak, self.spec.keep_under)

    @property
    def headroom(self) -> float | None:
        """Power in kW that may be drawn for the rest of this block; None outside the window."""
        if self._start is None or not self._inside:
            return None
        room = self.limit * self._known - self._used
        if room <= 0:
            return 0.0
        left = self._left / 3600
        return HEADROOM_CAP if left <= 0 else clamp(room / left, 0.0, HEADROOM_CAP)

    @property
    def guard(self) -> bool:
        """On when the running block is heading over the limit."""
        return self._guard

    def cost(self, days_in_month: int) -> float:
        """The demand charge for this month so far."""
        return self.spec.rate * self._peak * days_in_month

    def extra(self, kw: float, days_in_month: int) -> float:
        """What a block averaging kw would add to this month's charge."""
        return self.spec.rate * max(kw - self._peak, 0.0) * days_in_month

    def dump(self) -> dict[str, Any]:
        """State worth keeping: the peak, its month and the running block."""
        data: dict[str, Any] = {"peak": self._peak, "month": self._peak_month}
        if self._counted:
            data["counted"] = True
        if self._start is not None:
            data["block"] = {
                "start": self._start.isoformat(),
                "used": self._used,
                "measured": self._measured,
            }
        return data

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        month = data.get("month")
        if isinstance(month, str) and _MONTH.fullmatch(month):
            self._peak = max(saved_number(data.get("peak"), 0.0), 0.0)
            self._peak_month = month
            # Older versions saved 0 for a peak of nothing and for no peak at all.
            self._counted = data.get("counted") is True or self._peak > 0
        self._saved = self._saved_block(data.get("block"))

    def _saved_block(self, block: Any) -> tuple[datetime, float, float] | None:
        if not isinstance(block, dict) or not isinstance(block.get("start"), str):
            return None
        try:
            start = datetime.fromisoformat(block["start"])
        except ValueError:
            return None
        if start.tzinfo is None:
            return None
        used = max(saved_number(block.get("used"), 0.0), 0.0)
        measured = clamp(
            saved_number(block.get("measured"), 0.0), 0.0, self.spec.block_s
        )
        return start.astimezone(UTC), used, measured
