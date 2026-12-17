"""Electricity prices: flat, time of use, seasonal, weekend, holiday, dynamic."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

DAY_GROUPS: dict[str, frozenset[int]] = {
    "all": frozenset(range(7)),
    "weekdays": frozenset(range(5)),
    "weekends": frozenset((5, 6)),
}


def parse_time(text: str | time) -> int:
    """Minutes after midnight. '24:00' is allowed as an end time."""
    if isinstance(text, time):
        return text.hour * 60 + text.minute
    hours, minutes = (int(part) for part in text.split(":")[:2])
    total = hours * 60 + minutes
    if not 0 <= total <= 1440 or minutes > 59:
        raise ValueError(f"not a time of day: {text}")
    return total


@dataclass(frozen=True)
class Window:
    """One price period. A window may wrap past midnight.

    The day and month tests use the calendar day each instant falls on, which is
    how retailers bill it.
    """

    name: str
    rate: float
    start: int
    end: int
    days: str = "all"
    months: frozenset[int] = frozenset()

    def covers(self, when: datetime, holiday: bool) -> bool:
        """Whether this local time falls in the window."""
        if self.months and when.month not in self.months:
            return False
        weekday = 6 if holiday else when.weekday()
        if weekday not in DAY_GROUPS[self.days]:
            return False
        minute = when.hour * 60 + when.minute
        if self.start == self.end:
            return True
        if self.start < self.end:
            return self.start <= minute < self.end
        return minute >= self.start or minute < self.end


@dataclass
class Tariff:
    """A power plan. The first matching window wins, else the base rate."""

    name: str
    base_rate: float
    windows: list[Window] = field(default_factory=list)
    export_rate: float = 0.0
    export_windows: list[Window] = field(default_factory=list)
    supply_per_day: float = 0.0
    is_holiday: Callable[[date], bool] = lambda _: False
    # Real-time prices keyed by UTC-comparable slot start; these beat windows.
    dynamic_import: list[tuple[datetime, datetime, float]] = field(default_factory=list)
    dynamic_export: list[tuple[datetime, datetime, float]] = field(default_factory=list)
    # Temporary prices such as a free-power hour. These beat everything.
    events: list[tuple[datetime, datetime, float]] = field(default_factory=list)
    live: bool = False  # the windows are only a fallback for real-time prices

    @staticmethod
    def _lookup(
        table: Iterable[tuple[datetime, datetime, float]], when: datetime
    ) -> float | None:
        return next((rate for start, end, rate in table if start <= when < end), None)

    def is_known(self, when: datetime) -> bool:
        """Whether this price is the real one and not a fallback."""
        return not self.live or any(
            self._lookup(table, when) is not None
            for table in (self.events, self.dynamic_import)
        )

    def keep_price(self, when: datetime) -> bool:
        """Whether the plan alone cannot tell later what this hour cost."""
        if self.live:
            return self.is_known(when)
        hour = when.replace(minute=0, second=0, microsecond=0)
        until = hour + timedelta(hours=1)
        return any(start < until and end > hour for start, end, _ in self.events)

    def import_rate(self, when: datetime) -> float:
        """Price to buy one kWh at this local time."""
        for table in (self.events, self.dynamic_import):
            rate = self._lookup(table, when)
            if rate is not None:
                return rate
        holiday = self.is_holiday(when.date())
        for window in self.windows:
            if window.covers(when, holiday):
                return window.rate
        return self.base_rate

    def export_price(self, when: datetime) -> float:
        """Price paid for one exported kWh at this local time."""
        rate = self._lookup(self.dynamic_export, when)
        if rate is not None:
            return rate
        holiday = self.is_holiday(when.date())
        for window in self.export_windows:
            if window.covers(when, holiday):
                return window.rate
        return self.export_rate

    def period_name(self, when: datetime) -> str:
        """Name of the price period in force."""
        if self._lookup(self.events, when) is not None:
            return "Event"
        if self._lookup(self.dynamic_import, when) is not None:
            return "Live price"
        holiday = self.is_holiday(when.date())
        for window in self.windows:
            if window.covers(when, holiday):
                return window.name
        return "Base rate"

    def next_change(self, when: datetime, limit_hours: int = 36) -> datetime | None:
        """Next time the import price changes, to the minute."""
        now_rate = self.import_rate(when)
        probe = when.replace(second=0, microsecond=0)
        for _ in range(limit_hours * 60):
            probe += timedelta(minutes=1)
            if self.import_rate(probe) != now_rate:
                return probe
        return None
