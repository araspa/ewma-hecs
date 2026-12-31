# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How far the solar and the battery have paid for themselves.

The saving is the one HECS already works out: what the same home would have paid
without them, less what it paid. Only energy money counts. Wear, loan interest and
upkeep do not.

The month in which the cost is met is a forecast. A year has seasons, so each month
of the year is taken from days measured in that month. A month that was never
measured counts like the weakest month that was.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .daybook import Day, DayBook, Month
from .ewma import saved_number

SOLAR, BATTERY, BOTH = "solar", "battery", "both"

# The names of the answers in the options.
SOLAR_COST, SOLAR_SINCE, SOLAR_SAVED = "solar_cost", "solar_since", "solar_saved"
BATTERY_COST = "battery_cost"
BATTERY_SINCE = "battery_since"
BATTERY_SAVED = "battery_saved"
BOTH_COST = "both_cost"

MIN_DAYS = 90  # measured days before any month is named
MONTH_DAYS = 20  # measured days before a month of the year speaks for itself
MAX_MONTHS = 600  # further away than 50 years is not named
FEBRUARY = 28.25


@dataclass(frozen=True)
class Item:
    """One sum of money to earn back."""

    key: str  # SOLAR, BATTERY or BOTH
    cost: float
    since: date
    saved_before: float = 0.0  # saved before HECS began to measure


@dataclass(frozen=True)
class Payback:
    """Where one item stands, counted up to the day before today."""

    cost: float
    saved: float | None  # None while nothing is measured and nothing was typed
    saved_before: float
    days_measured: int
    days_not_measured: int
    days_needed: int  # measured days still needed before a month is named
    months_measured: int  # of the 12 months of the year
    month: str | None = None  # "2031-03", when the cost is expected to be met
    why_no_month: str | None = None

    @property
    def left(self) -> float | None:
        """What still has to be saved."""
        return None if self.saved is None else max(self.cost - self.saved, 0.0)

    @property
    def paid_off(self) -> bool:
        """Whether the whole cost has been saved."""
        return self.saved is not None and self.saved >= self.cost - 0.005

    @property
    def share(self) -> float | None:
        """Percent of the cost that has been saved."""
        if self.saved is None:
            return None
        return 100.0 if self.paid_off else max(100 * self.saved / self.cost, 0.0)


def _since(options: Mapping[str, Any], key: str) -> date | None:
    try:
        return date.fromisoformat(options.get(key) or "")
    except (TypeError, ValueError):
        return None


def items(options: Mapping[str, Any], *, solar: bool, battery: bool) -> list[Item]:
    """What the owner filled in. Without a cost or a start day there is nothing."""

    def money(key: str) -> float:
        return max(saved_number(options.get(key), 0.0), 0.0)

    both = money(BOTH_COST)
    if both and (solar or battery):
        days = [_since(options, k) for k in (SOLAR_SINCE, BATTERY_SINCE)]
        started = [day for day in days if day is not None]
        if not started:
            return []
        before = money(SOLAR_SAVED) + money(BATTERY_SAVED)
        return [Item(BOTH, both, min(started), before)]
    found = []
    for key, has, names in (
        (SOLAR, solar, (SOLAR_COST, SOLAR_SINCE, SOLAR_SAVED)),
        (BATTERY, battery, (BATTERY_COST, BATTERY_SINCE, BATTERY_SAVED)),
    ):
        cost, since = money(names[0]), _since(options, names[1])
        if has and cost and since is not None:
            found.append(Item(key, cost, since, money(names[2])))
    return found


def _part(key: str, line: Day | Month) -> float:
    """What this item saved in a day or a month."""
    if key == BATTERY:
        return line.battery
    return line.saved - line.battery if key == SOLAR else line.saved


def _month_of(
    left: float, rates: Mapping[int, float], rest: float, today: date
) -> str | None:
    """The month in which `left` is met, at these savings a day for each month."""
    day = today
    for _ in range(MAX_MONTHS):
        length = monthrange(day.year, day.month)[1]
        gain = rates.get(day.month, rest) * (length - day.day + 1)
        if gain > 0 and gain >= left:
            return f"{day:%Y-%m}"
        left -= gain
        day = day.replace(day=1) + timedelta(days=length)
    return None


def payback(item: Item, book: DayBook, today: date) -> Payback:
    """Add up what was saved since the start, and name the month it pays off."""
    days = {d: line for d, line in book.days.items() if item.since <= d < today}
    # A month that began before the start day cannot be split, so it is left out.
    months = [
        m for m in book.months.values() if date.fromisoformat(m.first) >= item.since
    ]
    first = book.first
    # Typed savings are from before HECS measured. Later they would count twice.
    before = item.saved_before if first is None or item.since < first else 0.0
    saved = None
    if days or months or before:
        lines: list[Day | Month] = [*days.values(), *months]
        saved = before + sum(_part(item.key, line) for line in lines)
    full = {d: line for d, line in days.items() if line.full}
    counted = len(full) + round(sum((m.full for m in months), 0.0))
    by_month: dict[int, list[float]] = {}
    for day, line in full.items():
        by_month.setdefault(day.month, []).append(_part(item.key, line))
    rates = {m: sum(v) / len(v) for m, v in by_month.items() if len(v) >= MONTH_DAYS}
    needed = max(MIN_DAYS - len(full), 0)
    month = why = None
    if saved is not None and saved >= item.cost - 0.005:
        why = "paid_off"
    elif needed or not rates:
        needed = needed or MONTH_DAYS
        why = "too_little_data"
    else:
        weakest = min(rates.values())
        year = sum(
            rates.get(m, weakest) * (FEBRUARY if m == 2 else monthrange(2001, m)[1])
            for m in range(1, 13)
        )
        if year <= 0:
            why = "no_saving"
        else:
            month = _month_of(item.cost - (saved or 0.0), rates, weakest, today)
            why = None if month else "too_far"
    return Payback(
        cost=item.cost,
        saved=saved,
        saved_before=before,
        days_measured=counted,
        days_not_measured=max((today - item.since).days - counted, 0),
        days_needed=needed,
        months_measured=len(rates),
        month=month,
        why_no_month=why,
    )
