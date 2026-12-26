# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Electricity prices: flat, time of use, seasonal, weekend, holiday, dynamic."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from itertools import pairwise

from .allowance import Tier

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
    if not 0 <= total <= 1440 or not 0 <= minutes <= 59:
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
    # Only this many kWh a local day cost `rate`. None is no limit.
    limit: float | None = None
    after: float | None = None  # the price after the limit; None is the base rate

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
        # Datetimes with the same zone object compare by wall time. During a
        # clock rollback that would give both occurrences the same price.
        instant = when.astimezone(UTC) if when.tzinfo else when
        return next(
            (rate for start, end, rate in table if start <= instant < end), None
        )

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
        # The ledger closes on UTC hours, including in fractional-offset zones.
        instant = when.astimezone(UTC) if when.tzinfo else when
        hour = instant.replace(minute=0, second=0, microsecond=0)
        until = hour + timedelta(hours=1)
        return any(start < until and end > hour for start, end, _ in self.events)

    def import_rate(self, when: datetime) -> float:
        """Price to buy one kWh at this local time."""
        for table in (self.events, self.dynamic_import):
            rate = self._lookup(table, when)
            if rate is not None:
                return rate
        window = self._window(when)
        return self.base_rate if window is None else window.rate

    def _window(self, when: datetime) -> Window | None:
        """The price period in force, leaving events and live prices aside."""
        holiday = self.is_holiday(when.date())
        return next((w for w in self.windows if w.covers(when, holiday)), None)

    @property
    def limited(self) -> bool:
        """Whether any price period has a daily limit."""
        return not self.live and any(w.limit is not None for w in self.windows)

    def after_rate(self, window: Window) -> float:
        """The price once a period's daily limit is used."""
        return self.base_rate if window.after is None else window.after

    def segments(
        self,
        start: datetime,
        end: datetime,
        from_ts: float | None = None,
        to_ts: float | None = None,
    ) -> Iterator[tuple[float, float, float, Window | None, str | None]]:
        """(start, end, price, period, allowance key) for each unchanged stretch.

        Times are timestamps. The key is set only inside a limited period. The
        clock times give the zone; `from_ts` and `to_ts` keep parts of a second.
        """
        zone = start.tzinfo
        first = start.timestamp() if from_ts is None else from_ts
        last = end.timestamp() if to_ts is None else to_ts
        if last <= first:
            return
        cuts = self._cuts(
            (self.events, self.dynamic_import),
            self.windows,
            datetime.fromtimestamp(first, zone),
            datetime.fromtimestamp(last, zone),
        )
        stamps = sorted({first, last, *(c.timestamp() for c in cuts[1:-1])})
        for a, b in pairwise(stamps):
            when = datetime.fromtimestamp(a, zone)
            window = None
            if (
                self._lookup(self.events, when) is None
                and self._lookup(self.dynamic_import, when) is None
            ):
                window = self._window(when)
            key = None
            if window is not None and window.limit is not None and not self.live:
                key = f"{when.date().isoformat()}|{window.name}"
            yield a, b, self.import_rate(when), window, key

    def tier(self, start: datetime, end: datetime) -> Tier | None:
        """The limited period inside a stretch of time, with its whole limit left."""
        if not self.limited:
            return None
        inside: dict[str, tuple[float, Window]] = {}
        whole = end.timestamp() - start.timestamp()
        for a, b, _, window, key in self.segments(start, end):
            if key is not None and window is not None:
                inside[key] = (inside.get(key, (0.0, window))[0] + b - a, window)
        if not inside or whole <= 0:
            return None
        key, (seconds, window) = max(inside.items(), key=lambda item: item[1][0])
        limit = window.limit or 0.0
        return Tier(
            key,
            min(seconds / whole, 1.0),
            self.after_rate(window) - window.rate,
            limit,
            limit,
        )

    def price_past_limit(self, when: datetime) -> float:
        """Price to buy once any daily limit at this time is used up."""
        window = self._window(when) if self.limited else None
        if window is None or window.limit is None:
            return self.import_rate(when)
        return self.price_now(when, {f"{when.date().isoformat()}|{window.name}"})

    def price_now(self, when: datetime, spent: Collection[str] = ()) -> float:
        """Price to buy now, when these days' limits are used up."""
        if spent:
            window = self._window(when)
            if (
                window is not None
                and window.limit is not None
                and f"{when.date().isoformat()}|{window.name}" in spent
                and self._lookup(self.events, when) is None
                and self._lookup(self.dynamic_import, when) is None
            ):
                return self.after_rate(window)
        return self.import_rate(when)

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

    def import_over(self, start: datetime, end: datetime) -> float:
        """Average price to buy from start to end.

        Live prices can change every five minutes, so a half-hour slot is priced by
        the time each price lasts inside it, not by the price at its first minute.
        """
        return self._over(
            self.import_rate,
            (self.events, self.dynamic_import),
            self.windows,
            start,
            end,
        )

    def export_over(self, start: datetime, end: datetime) -> float:
        """Average price paid for exports from start to end."""
        return self._over(
            self.export_price, (self.dynamic_export,), self.export_windows, start, end
        )

    @staticmethod
    def _over(
        rate: Callable[[datetime], float],
        tables: Iterable[Iterable[tuple[datetime, datetime, float]]],
        windows: Iterable[Window],
        start: datetime,
        end: datetime,
    ) -> float:
        zone = start.tzinfo
        *cuts, end = Tariff._cuts(tables, windows, start, end)
        start = cuts[0]
        if len(cuts) == 1:
            return rate(start if zone is None else start.astimezone(zone))
        cuts.append(end)
        paid = sum(
            # Live price edges may be in UTC; the windows must read the local clock.
            rate(a if zone is None else a.astimezone(zone)) * (b - a).total_seconds()
            for a, b in pairwise(cuts)
        )
        return paid / (end - start).total_seconds()

    @staticmethod
    def _cuts(
        tables: Iterable[Iterable[tuple[datetime, datetime, float]]],
        windows: Iterable[Window],
        start: datetime,
        end: datetime,
    ) -> list[datetime]:
        """The start, every moment a price can change, and the end."""
        edges = []
        offset = start.utcoffset()
        if offset is not None:
            if end.utcoffset() != offset:
                # The clocks change in between, and any minute can be a new price.
                first = start.astimezone(UTC).replace(second=0, microsecond=0)
                count = int((end.astimezone(UTC) - first) / timedelta(minutes=1))
                edges = [first + timedelta(minutes=n) for n in range(1, count + 1)]
            # Times in one zone are subtracted as the clock shows them, which is wrong
            # by an hour when the clocks change. A fixed offset counts real time.
            fixed = timezone(offset)
            start, end = start.astimezone(fixed), end.astimezone(fixed)
        # Fixed windows change price on the local clock, and so can the day itself.
        minutes = {0, *(m for window in windows for m in (window.start, window.end))}
        day = datetime.combine(start.date(), time(), start.tzinfo)
        while day < end:
            edges += [day + timedelta(minutes=m) for m in minutes]
            day += timedelta(days=1)
        # Distinct edges can have the same local minute in a repeated hour.
        edges += [
            edge.astimezone(UTC) if edge.tzinfo else edge
            for table in tables
            for row in table
            for edge in row[:2]
        ]
        cuts = sorted({start, *(edge for edge in edges if start < edge < end)})
        return [*cuts, end]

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

    def next_change(
        self, when: datetime, limit_hours: int = 36, spent: Collection[str] = ()
    ) -> datetime | None:
        """Next time the import price changes, to the minute."""
        now_rate = self.price_now(when, spent)
        zone = when.tzinfo
        probe = when.replace(second=0, microsecond=0)
        if zone is not None:  # step in real minutes, also when the clocks change
            probe = probe.astimezone(UTC)
        for _ in range(limit_hours * 60):
            probe += timedelta(minutes=1)
            here = probe if zone is None else probe.astimezone(zone)
            if self.price_now(here, spent) != now_rate:
                return here
        return None
