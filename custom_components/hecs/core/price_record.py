# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How far the forecast of a live price has turned out to be from the price.

A record to show. Nothing is decided from it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .ewma import Ewma, clamp, saved_number

LEADS_H = (1, 3, 6, 12, 24)  # how far ahead a forecast is remembered
SHOWN_AFTER = 48  # half hours compared before a figure is worth showing
SLOT_S = 1800
ENOUGH_S = 1200  # of a half hour must have had a price for it to count
GAP_S = 180  # one sample stands for no longer than this
ALPHA = 0.05
# A price spike is real, but one must not set the typical error for weeks. Once a
# few half hours are known, one error counts for at most this many typical ones.
CLAMP_AFTER = 10
CLAMP_TIMES = 5.0
CLAMP_LEAST = 0.10  # per kWh, so a quiet market does not make the limit tiny
BIGGEST = 1000.0  # per kWh, anything beyond this is not a price

Rows = Sequence[tuple[float, float, float]]  # start, end, price


def mean_price(rows: Rows, start: float, end: float) -> float | None:
    """The price over a stretch of time, or None unless all of it is known."""
    total, until = 0.0, start
    for row_start, row_end, price in sorted(rows):
        if row_end <= until or row_start > until + 1:
            continue
        upto = min(row_end, end)
        total += price * (upto - until)
        until = upto
        if until >= end:
            return total / (end - start)
    return None


class LeadError:
    """The typical error at one lead time, and which way it leans."""

    def __init__(self) -> None:
        """Nothing compared yet."""
        self.size = Ewma(alpha=ALPHA, low=0.0, high=BIGGEST)
        self.lean = Ewma(alpha=ALPHA, low=-BIGGEST, high=BIGGEST, max_drop=float("inf"))
        self.count = 0

    def add(self, error: float) -> None:
        """Take in one forecast minus actual."""
        if self.count >= CLAMP_AFTER:
            limit = max(CLAMP_LEAST, CLAMP_TIMES * self.size.get(0.0))
            error = clamp(error, -limit, limit)
        self.size.update(abs(error))
        self.lean.update(error)
        self.count += 1

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "size": self.size.dump(),
            "lean": self.lean.dump(),
            "count": self.count,
        }

    def load(self, saved: Any) -> None:
        """Restore, only when both figures and the count are whole."""
        if not isinstance(saved, dict):
            return
        size, lean = LeadError(), LeadError()
        size.size.load(saved.get("size"))
        lean.lean.load(saved.get("lean"))
        count = int(saved_number(saved.get("count"), 0))
        if count > 0 and size.size.value is not None and lean.lean.value is not None:
            self.size, self.lean, self.count = size.size, lean.lean, count


class Side:
    """Buying or selling: what was forecast, what applied, and the errors."""

    def __init__(self, source: str | None, extra: float = 0.0) -> None:
        """For one price entity, and what is added to its prices."""
        self.source, self.extra = source, extra
        self.errors = {lead: LeadError() for lead in LEADS_H}
        self.pending: dict[int, dict[int, float]] = {}  # half hour, lead, forecast
        self.slot = 0
        self.sum = 0.0
        self.seconds = 0.0
        self.last = 0.0

    def observe(self, ts: float, price: float | None, rows: Rows) -> bool:
        """One update. price is what applies now, rows what is forecast.

        Unknown is None and no rows: neither is compared. True when a half hour
        was compared.
        """
        slot = int(ts // SLOT_S) * SLOT_S
        compared = False
        if slot != self.slot:
            compared = self._close()
            self.slot, self.sum, self.seconds = slot, 0.0, 0.0
        if price is not None and abs(price) <= BIGGEST:
            held = clamp(ts - max(self.last, slot), 0.0, GAP_S)
            self.sum += price * held
            self.seconds += held
        self.last = ts
        furthest = ts + max(LEADS_H) * 3600
        self.pending = {k: v for k, v in self.pending.items() if slot <= k <= furthest}
        for lead in LEADS_H:
            target = int((ts + lead * 3600) // SLOT_S) * SLOT_S
            if lead in self.pending.get(target, {}):
                continue
            forecast = mean_price(rows, target, target + SLOT_S)
            if forecast is not None and abs(forecast) <= BIGGEST:
                self.pending.setdefault(target, {})[lead] = forecast
        return compared

    def _close(self) -> bool:
        forecasts = self.pending.pop(self.slot, {})
        if self.seconds < ENOUGH_S or not forecasts:
            return False
        actual = self.sum / self.seconds
        for lead, forecast in forecasts.items():
            self.errors[lead].add(forecast - actual)
        return True

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "source": self.source,
            "extra": self.extra,
            "errors": {str(k): v.dump() for k, v in self.errors.items() if v.count},
            "pending": [
                [slot, lead, forecast]
                for slot, leads in self.pending.items()
                for lead, forecast in leads.items()
            ],
            "now": [self.slot, self.sum, self.seconds, self.last],
        }

    def load(self, saved: Any) -> None:
        """Restore what belongs to the same price entity, and only sound values."""
        if not isinstance(saved, dict) or saved.get("source") != self.source:
            return
        errors = saved.get("errors")
        if isinstance(errors, dict):
            for lead, record in self.errors.items():
                record.load(errors.get(str(lead)))
        if saved.get("extra", self.extra) != self.extra:
            return  # forecasts noted with another added cost cannot be compared
        pending = saved.get("pending")
        for row in pending if isinstance(pending, list) else []:
            if not isinstance(row, list) or len(row) != 3 or row[1] not in LEADS_H:
                continue
            slot = int(saved_number(row[0], -1.0))
            forecast = saved_number(row[2], float("inf"))
            if slot >= 0 and abs(forecast) <= BIGGEST:
                self.pending.setdefault(slot, {})[int(row[1])] = forecast
        now = saved.get("now")
        if isinstance(now, list) and len(now) == 4:
            slot_saved, _, seconds, last = (saved_number(v, -1.0) for v in now)
            total = saved_number(now[1], float("inf"))
            sound = 0 <= seconds <= SLOT_S and abs(total) <= BIGGEST * seconds
            if slot_saved >= 0 and last >= 0 and sound:
                self.slot, self.last = int(slot_saved), last
                self.sum, self.seconds = total, seconds


class PriceRecord:
    """The record for the price to buy and, where there is one, the price to sell."""

    def __init__(
        self, buying: str | None, selling: str | None, extra: float = 0.0
    ) -> None:
        """For the entities the live plan reads. extra is added to buying only."""
        self.sides = {"buy": Side(buying, extra), "sell": Side(selling)}

    def shown(self, side: str, lead: int) -> float | None:
        """The typical error, once enough half hours have been compared."""
        record = self.sides[side].errors[lead]
        return record.size.value if record.count >= SHOWN_AFTER else None

    def figures(self) -> dict[str, dict[str, dict[str, float | int | None]]]:
        """Numbers only. Each lead time with its count, and errors once there are."""
        found: dict[str, dict[str, dict[str, float | int | None]]] = {}
        for name, side in self.sides.items():
            for lead, record in side.errors.items():
                if not record.count:
                    continue
                ready = record.count >= SHOWN_AFTER
                size, lean = record.size.value, record.lean.value
                found.setdefault(name, {})[f"{lead}h"] = {
                    "typical_error": round(size, 4)
                    if ready and size is not None
                    else None,
                    "lean": round(lean, 4) if ready and lean is not None else None,
                    "half_hours": record.count,
                }
        return found

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {name: side.dump() for name, side in self.sides.items()}

    def load(self, saved: Any) -> None:
        """Restore, ignoring anything damaged or from another price entity."""
        if isinstance(saved, dict):
            for name, side in self.sides.items():
                side.load(saved.get(name))
