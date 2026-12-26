# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A daily limit on a cheap or free price period.

The first kWh of the period each local day cost the period's price, the rest the
price after the limit. A limit belongs to a calendar day and a period name, so
windows with one name share it. A window that runs past midnight counts each kWh
on the day it is bought.

Only bought energy counts. Grid use is taken as even over a time that is priced
in one piece, such as a slot or a saved hour.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta
from math import isfinite
from typing import Any

MOST_LIMIT_KWH = 1000.0  # more than any home buys in one period of a day
# Time missed in a period before HECS says that the use is not fully known.
GRACE_S = 180.0

Clock = Callable[[int], datetime]  # UTC timestamp to local time


@dataclass(frozen=True)
class Tier:
    """The limited period inside one stretch of time."""

    key: str  # the local day and the period's name
    share: float  # part of the stretch that falls in the period
    extra: float  # price after the limit, less the price before it
    limit: float  # kWh a day
    left: float  # kWh still at the period's price

    def cost(self, before: float, kwh: float) -> float:
        """What buying `kwh` costs on top, after `before` kWh of the period."""
        inside = kwh * self.share
        return self.extra * (
            max(before + inside - self.left, 0.0) - max(before - self.left, 0.0)
        )


@dataclass
class Used:
    """Counts what one series of grid imports has used of each day's limit."""

    kwh: dict[str, float] = field(default_factory=dict)

    def charge(self, tier: Tier | None, bought: float) -> float:
        """Add this import and return what it costs above the period's price."""
        if tier is None:
            return 0.0
        before = self.kwh.get(tier.key, 0.0)
        self.kwh[tier.key] = before + bought * tier.share
        return tier.cost(before, bought)

    def slot_left(self, tier: Tier) -> Tier:
        """The same period with what this series has used taken off."""
        return replace(tier, left=max(tier.left - self.kwh.get(tier.key, 0.0), 0.0))

    def marginal(self, tier: Tier | None, price: float) -> float:
        """What one more kWh costs now, where `price` is the period's price."""
        if tier is None or self.kwh.get(tier.key, 0.0) < tier.left - 1e-9:
            return price
        return price + tier.extra * tier.share


@dataclass(frozen=True)
class Use:
    """How far today's limit of one period is used."""

    name: str
    limit: float
    used: float  # kWh measured in the period, the least that was bought
    missing_s: float  # time of the period so far that nobody measured
    total_s: float  # length of the period in the whole day

    @property
    def complete(self) -> bool:
        """Whether all of the period so far was measured."""
        return self.missing_s <= GRACE_S

    @property
    def planned(self) -> float:
        """What the price and the plan count as used.

        Time nobody measured counts as taking its even share of the limit, so a
        restart or a gap never leaves the whole limit on offer.
        """
        if self.complete or self.total_s <= 0:
            return self.used
        return self.used + self.limit * min(self.missing_s / self.total_s, 1.0)

    @property
    def left(self) -> float:
        """KWh still at the period's price, as far as HECS plans with it."""
        return max(self.limit - self.planned, 0.0)


def day_bounds(day: datetime) -> tuple[datetime, datetime]:
    """Local midnight at the start and the end of the day of `day`."""
    start = datetime.combine(day.date(), time(), day.tzinfo)
    return start, datetime.combine(day.date() + timedelta(days=1), time(), day.tzinfo)


def use_today(
    tariff: Any,
    rows: Mapping[int, Any],
    drawn: Mapping[int, Mapping[str, list[float]]],
    now: float,
    clock: Clock,
) -> dict[str, Use]:
    """Use of each limited period of the local day of `now`, by day and name.

    `drawn` holds, for each UTC hour, the kWh and seconds that were measured
    inside limited periods. An hour without that record takes its share of the
    hour's grid import by time.
    """
    if not tariff.limited:
        return {}
    start, end = day_bounds(clock(int(now)))
    found: dict[str, list[float]] = {}  # limit, used, measured, elapsed, total
    names: dict[str, str] = {}
    for begin, stop, _, window, key in tariff.segments(start, end):
        if key is None:
            continue
        names[key] = window.name
        item = found.setdefault(key, [window.limit, 0.0, 0.0, 0.0, 0.0])
        item[0] = max(item[0], window.limit)
        item[4] += stop - begin
    if not found:
        return {}
    first = start.timestamp()
    for hour in range(int(first // 3600) * 3600, int(now) + 1, 3600):
        begin, stop = max(float(hour), first), min(hour + 3600.0, now, end.timestamp())
        if stop <= begin:
            continue
        inside: dict[str, float] = {}
        for a, b, _, _, key in tariff.segments(clock(int(begin)), clock(int(stop))):
            if key in found:
                inside[key] = inside.get(key, 0.0) + b - a
        row = rows.get(hour)
        record = drawn.get(hour, {})
        for key, seconds in inside.items():
            item = found[key]
            item[3] += seconds
            if key in record:
                item[1] += record[key][0]
                item[2] += min(record[key][1], seconds)
            elif row is not None and row.seconds > 0:
                share = seconds / (min(hour + 3600.0, now) - hour)
                item[1] += row.grid_in * min(share, 1.0)
                item[2] += min(row.seconds * share, seconds)
    return {
        key: Use(names[key], limit, used, max(elapsed - measured, 0.0), total)
        for key, (limit, used, measured, elapsed, total) in found.items()
    }


def bill_import(
    tariff: Any,
    ledger: Any,
    hour: int,
    start: float,
    end: float,
    kwh: float,
    clock: Clock,
) -> float | None:
    """Money for `kwh` bought from `start` to `end`, within one ledger hour.

    None when no limited period is touched, so the ledger prices it as always.
    """
    if not tariff.limited or end <= start:
        return None
    pieces = list(tariff.segments(clock(int(start)), clock(int(start)), start, end))
    if all(key is None for *_, key in pieces):
        return None
    money = 0.0
    for begin, stop, rate, window, key in pieces:
        part = kwh * (stop - begin) / (end - start)
        money += part * rate
        if key is None:
            continue
        # The record of this hour comes first, so its row is not counted as well.
        entry = ledger.drawn.setdefault(hour, {}).setdefault(key, [0.0, 0.0])
        use = use_today(tariff, ledger.rows, ledger.drawn, begin, clock).get(key)
        # Time up to `begin` leaves out what this hour has recorded already.
        before = max(use.used if use else 0.0, _recorded(ledger.drawn, key))
        extra = tariff.after_rate(window) - window.rate
        money += extra * (
            max(before + part - window.limit, 0.0) - max(before - window.limit, 0.0)
        )
        entry[0] += part
        entry[1] += stop - begin
    return money


def _recorded(drawn: Mapping[int, Mapping[str, list[float]]], key: str) -> float:
    return sum(record[key][0] for record in drawn.values() if key in record)


def dump_drawn(drawn: Mapping[int, Mapping[str, list[float]]]) -> dict[str, Any]:
    """Compact form for storage."""
    return {
        str(hour): {key: [round(v, 4) for v in value] for key, value in record.items()}
        for hour, record in drawn.items()
    }


def load_drawn(data: Any, hours: Iterable[int]) -> dict[int, dict[str, list[float]]]:
    """Restore the records of saved hours, dropping anything damaged."""
    found: dict[int, dict[str, list[float]]] = {}
    if not isinstance(data, dict):
        return found
    for hour in hours:
        record = data.get(str(hour))
        if not isinstance(record, dict):
            continue
        for key, value in record.items():
            if (
                isinstance(key, str)
                and isinstance(value, list)
                and len(value) == 2
                and all(
                    isinstance(v, int | float)
                    and not isinstance(v, bool)
                    and isfinite(v)
                    and v >= 0
                    for v in value
                )
                and value[1] <= 3600
            ):
                found.setdefault(hour, {})[key] = [float(v) for v in value]
    return found
