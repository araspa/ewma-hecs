# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Turns live power readings into hourly energy rows.

A row only counts as evidence when the house was measured for nearly all of the
hour. Gaps are left as gaps: a missing reading is never treated as zero.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from math import isfinite, nan
from typing import Any

from .allowance import load_drawn
from .ewma import saved_number

MAX_GAP_S = 180.0
FULL_HOUR_S = 3300.0
LATER_FIELDS = 3  # added after the first saved histories


@dataclass(frozen=True)
class Snapshot:
    """One consistent reading of the site. All powers are kW and never negative."""

    ts: float
    pv: float
    load: float
    grid_in: float
    grid_out: float
    batt_in: float = 0.0
    batt_out: float = 0.0
    soc: float | None = None
    ev: float = 0.0
    flex: float = 0.0
    t_out: float | None = None
    t_in: float | None = None
    price_in: float = 0.0
    price_out: float = 0.0
    throttled: bool = False
    usual: bool = True  # nobody away, no guests
    keep_price: bool = False  # the plan alone cannot tell this price later
    live_price: bool = False  # live import and any required export price verified
    # kWh since the reading before this one, by the meter's own counters. None
    # leaves it to the power readings.
    bought: float | None = None
    sold: float | None = None

    @property
    def base_load(self) -> float:
        """House load without cars and flexible loads."""
        return max(self.load - self.ev - self.flex, 0.0)


@dataclass
class HourRow:
    """Energy for one clock hour. `ts` is the UTC start of the hour."""

    ts: int
    pv: float = 0.0
    load: float = 0.0
    ev: float = 0.0
    flex: float = 0.0
    grid_in: float = 0.0
    grid_out: float = 0.0
    batt_in: float = 0.0
    batt_out: float = 0.0
    cost: float = 0.0
    credit: float = 0.0
    seconds: float = 0.0
    throttled_s: float = 0.0
    t_out: float | None = None
    soc: float | None = None
    unusual_s: float = 0.0  # time the house was set to away or guests
    price_in: float | None = None  # average of a live price or an event
    price_out: float | None = None

    @property
    def complete(self) -> bool:
        """Whether this hour is good enough to learn from."""
        return self.seconds >= FULL_HOUR_S

    @property
    def base_load(self) -> float:
        """House energy without cars and flexible loads."""
        return max(self.load - self.ev - self.flex, 0.0)

    def dump(self) -> list[float | None]:
        """Compact form for storage."""
        return [
            round(v, 4) if isinstance(v, float) else v for v in asdict(self).values()
        ]

    @classmethod
    def restore(cls, data: list[Any]) -> HourRow | None:
        """Rebuild from storage; None when the record is malformed."""
        names = [f.name for f in fields(cls)]
        if not isinstance(data, list) or not len(names) - LATER_FIELDS <= len(
            data
        ) <= len(names):
            return None
        for name, value in zip(names, data, strict=False):
            optional = name in ("t_out", "soc", "price_in", "price_out")
            if value is None and optional:
                continue
            if not isfinite(saved_number(value, nan)):
                return None
        row = cls(**dict(zip(names, data, strict=False)))
        # Reject a damaged row before it can become a key, a complete day or
        # a non-finite bill. Money, prices and temperatures may be negative.
        if (
            not -62_135_596_800 <= row.ts < 253_402_300_800
            or not 0 <= row.seconds <= 3600
            or (row.soc is not None and not 0 <= row.soc <= 100)
        ):
            return None
        return row


def dump_rows(rows: list[HourRow]) -> list[list[float | None]]:
    """Compact form of many hours. Slow for a year of them."""
    return [row.dump() for row in sorted(rows, key=lambda row: row.ts)]


@dataclass
class Ledger:
    """Integrates snapshots into hours and keeps the recent history."""

    keep_hours: int = 24 * 400
    rows: dict[int, HourRow] = field(default_factory=dict)
    last: Snapshot | None = None
    # A price worth keeping can also be a fixed-plan event. Only separately
    # verified seconds may qualify the hour for a live tariff comparison.
    kept_s: dict[int, float] = field(default_factory=dict, repr=False)
    live_s: dict[int, float] = field(default_factory=dict, repr=False)
    # Seconds with a known outside temperature, for the open hour only. Not saved.
    temp_s: dict[int, float] = field(default_factory=dict, repr=False)
    # The hour that runs, with its average prices to buy and sell so far.
    hour_mean: tuple[int, float, float] | None = field(default=None, repr=False)
    # kWh and seconds measured inside limited price periods, by hour and day.
    drawn: dict[int, dict[str, list[float]]] = field(default_factory=dict, repr=False)
    # Prices bought energy when a limit is in force: (hour, from, to, kWh).
    # None, or an answer of None, leaves the price of the reading.
    bill_import: Callable[[int, float, float, float], float | None] | None = field(
        default=None, repr=False
    )

    def add(self, snap: Snapshot) -> list[HourRow]:
        """Add a reading. Returns hours that have just closed."""
        previous = self.last
        if previous is not None and snap.ts < previous.ts:
            return []
        self.last = snap
        if previous is None or snap.ts == previous.ts:
            return []
        if snap.ts - previous.ts <= MAX_GAP_S:
            self._integrate(previous, snap)
        old_hour, new_hour = int(previous.ts // 3600), int(snap.ts // 3600)
        if new_hour == old_hour:
            return []
        self._trim(new_hour * 3600)
        row = self.rows.get(old_hour * 3600)
        return [row] if row else []

    def _integrate(self, a: Snapshot, b: Snapshot) -> None:
        start = a.ts
        while start < b.ts:
            hour = int(start // 3600) * 3600
            end = min(b.ts, hour + 3600)
            row = self.rows.setdefault(hour, HourRow(ts=hour))
            # A restored hour may already cover this interval (clock rollback,
            # rounded storage, or backfill). Integrate only the uncovered tail.
            # Work in seconds from the hour to preserve sub-second precision.
            seconds = (end - hour) - max(start - hour, row.seconds)
            if seconds <= 0:
                start = end
                continue
            hours = seconds / 3600
            # A linear ramp crossing the hour has a different mean on each
            # side. The price, unlike power, changes in a step at the boundary.
            midpoint = ((end - a.ts) - seconds / 2) / (b.ts - a.ts)
            rate = a if start == a.ts else b
            for name in (
                "pv",
                "load",
                "ev",
                "flex",
                "grid_in",
                "grid_out",
                "batt_in",
                "batt_out",
            ):
                mean = getattr(a, name) * (1 - midpoint) + getattr(b, name) * midpoint
                kwh = mean * hours
                counted = {"grid_in": b.bought, "grid_out": b.sold}.get(name)
                if counted is not None:
                    # Shared out over the clock hours as the readings say.
                    whole = (getattr(a, name) + getattr(b, name)) / 2 * (b.ts - a.ts)
                    share = mean * seconds / whole if whole else seconds / (b.ts - a.ts)
                    kwh = counted * share
                setattr(row, name, getattr(row, name) + kwh)
                if name == "grid_in":
                    paid = None
                    if self.bill_import is not None:
                        paid = self.bill_import(hour, end - seconds, end, kwh)
                    row.cost += kwh * rate.price_in if paid is None else paid
                elif name == "grid_out":
                    row.credit += kwh * rate.price_out
            if b.t_out is not None:
                # Only the time the temperature was known has a weight. That time is
                # not saved, so after a restart the measured time stands in for it.
                old = b.t_out if row.t_out is None else row.t_out
                known = self.temp_s.get(hour, 0.0 if row.t_out is None else row.seconds)
                row.t_out = (old * known + b.t_out * seconds) / (known + seconds)
                self.temp_s = {hour: known + seconds}
            row.soc = b.soc
            if end < b.ts and a.soc is not None and b.soc is not None:
                row.soc = a.soc + (b.soc - a.soc) * (end - a.ts) / (b.ts - a.ts)
            if b.throttled:
                row.throttled_s += seconds
            if not b.usual:
                row.unusual_s += seconds
            if rate.keep_price:
                self.kept_s[hour] = self.kept_s.get(hour, 0.0) + seconds
                if rate.live_price:
                    self.live_s[hour] = self.live_s.get(hour, 0.0) + seconds
            # The average covers the whole hour, like its cost: an event can be set
            # or cancelled, and a live price can come or go, in the middle of it.
            old_in, old_out = rate.price_in, rate.price_out
            if self.hour_mean is not None and self.hour_mean[0] == hour:
                _, old_in, old_out = self.hour_mean
            elif row.price_in is not None and row.price_out is not None:
                old_in, old_out = row.price_in, row.price_out  # after a restart
            share = seconds / (row.seconds + seconds)
            mean_in = old_in + (rate.price_in - old_in) * share
            mean_out = old_out + (rate.price_out - old_out) * share
            self.hour_mean = hour, mean_in, mean_out
            if rate.keep_price or row.price_in is not None:
                row.price_in, row.price_out = mean_in, mean_out
            row.seconds += seconds
            start = end

    def _trim(self, newest: int) -> None:
        oldest = newest - self.keep_hours * 3600
        for ts in [ts for ts in self.rows if ts < oldest]:
            del self.rows[ts]
            self.kept_s.pop(ts, None)
            self.live_s.pop(ts, None)
            self.drawn.pop(ts, None)

    def between(self, start: float, end: float) -> list[HourRow]:
        """Rows whose hour starts in start <= ts < end, oldest first."""
        return [self.rows[ts] for ts in sorted(self.rows) if start <= ts < end]

    def dump(self) -> list[list[float | None]]:
        """Everything worth saving."""
        return dump_rows(list(self.rows.values()))

    def dump_kept(self) -> dict[str, list[float]]:
        """Price coverage stored alongside the original compact hourly rows."""
        return {
            str(ts): [round(seconds, 4), round(self.live_s.get(ts, 0.0), 4)]
            for ts, seconds in self.kept_s.items()
            if ts in self.rows
        }

    def load(self, data: Any, kept_s: Any = None, drawn: Any = None) -> None:
        """Restore saved rows, dropping malformed ones."""
        if not isinstance(data, list):
            return
        restored: list[int] = []
        for item in data:
            row = HourRow.restore(item)
            if row is not None:
                ts = int(row.ts)
                self.rows[ts] = row
                self.kept_s.pop(ts, None)
                self.live_s.pop(ts, None)
                self.temp_s.pop(ts, None)
                self.drawn.pop(ts, None)
                restored.append(ts)
                coverage = kept_s.get(str(ts)) if isinstance(kept_s, dict) else None
                if (
                    row.price_in is None
                    or row.price_out is None
                    or not isinstance(coverage, list)
                    or len(coverage) != 2
                ):
                    continue
                kept, live = (saved_number(v, -1.0) for v in coverage)
                if 0 <= live <= kept <= min(row.seconds, 3600.0) and kept > 0:
                    self.kept_s[ts] = kept
                    if live:
                        self.live_s[ts] = live
        self.drawn.update(load_drawn(drawn, restored))
