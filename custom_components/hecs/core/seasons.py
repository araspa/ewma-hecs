# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Compare the same measured energy on complete days of the local calendar."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, time, timedelta, tzinfo
from math import isfinite
from typing import Any

from .ledger import HourRow
from .savings import compare_plans
from .tariff import Tariff

HOUR_S = 3600
EPSILON_S = 0.001


def _complete_day(
    rows: Mapping[int, HourRow],
    day: date,
    zone: tzinfo,
    live: bool,
    kept_s: Mapping[int, float] | None,
) -> list[HourRow]:
    # Subtract absolute timestamps. A local day can include either occurrence
    # of a repeated hour, or no occurrence of a skipped hour.
    start = int(datetime.combine(day, time(), zone).timestamp())
    end = int(datetime.combine(day + timedelta(days=1), time(), zone).timestamp())
    if start % HOUR_S or end % HOUR_S or (end - start) // HOUR_S not in (23, 24, 25):
        return []  # Hourly totals cannot be split accurately across midnight.
    found = []
    for ts in range(start, end, HOUR_S):
        row = rows.get(ts)
        if (
            row is None
            or row.ts != ts
            or not abs(row.seconds - HOUR_S) <= EPSILON_S
            or not all(isfinite(x) and x >= 0 for x in (row.grid_in, row.grid_out))
        ):
            return []
        if live and (
            kept_s is None
            or not abs(kept_s.get(ts, 0.0) - row.seconds) <= EPSILON_S
            or row.price_in is None
            or row.price_out is None
            or not all(
                isfinite(x) for x in (row.price_in, row.price_out, row.cost, row.credit)
            )
        ):
            return []
        found.append(row)
    return found


def seasonal_comparison(
    rows: Mapping[int, HourRow],
    plans: Sequence[Tariff],
    now: datetime,
    *,
    own: Tariff,
    kept_s: Mapping[int, float] | None = None,
    covered: Collection[int] | None = None,
    demand: bool = False,
) -> dict[str, dict[str, Any]]:
    """Reprice complete shared local days through yesterday. Supply is included.

    Pass verified live seconds from Ledger.live_s. The current plan must be
    the same object as its entry in plans. No load or battery is rescheduled.
    On a fixed plan, an hour that kept a price without live seconds had a special
    price, and there the current plan costs what was paid. Pass in `covered` the hours
    whose kept price has a saved coverage: the price of any other hour can also be a
    live price from an older version, so it is no special price.
    """
    today = now.date()
    month = today.replace(day=1)
    previous = (month - timedelta(days=1)).replace(day=1)
    windows = {
        "this_month": (month, today),
        "last_month": (previous, month),
        "last_90_days": (today - timedelta(days=90), today),
    }
    zone = now.tzinfo
    blocked = None
    if demand:
        blocked = "demand_charge"
    elif zone is None or now.utcoffset() is None:
        blocked = "unknown_local_time"
    elif not any(plan is own for plan in plans):
        blocked = "missing_current_plan"

    def clock(ts: int) -> datetime:
        return datetime.fromtimestamp(ts, zone)

    # Reuse whole days between overlapping windows.
    days: dict[date, list[HourRow]] = {}
    if blocked is None and zone is not None:
        for ago in range(1, 91):
            day = today - timedelta(days=ago)
            batch = _complete_day(rows, day, zone, own.live, kept_s)
            if batch:
                days[day] = batch
    special = {
        row.ts
        for batch in days.values()
        for row in batch
        if not own.live
        and kept_s is not None
        and row.price_in is not None
        and not kept_s.get(row.ts)
        and (covered is None or row.ts in covered)
    }
    result = {}
    for key, (start, end) in windows.items():
        expected = (end - start).days
        included = [d for d in days if start <= d < end]
        shared = [r for d in sorted(included) for r in days[d]]
        costs = []
        if shared:
            for plan in plans:
                _, amount = compare_plans(shared, [plan], clock, own, special)[0]
                costs.append(
                    {
                        "name": plan.name,
                        "own": plan is own,
                        "cost": round(amount, 4)
                        if amount is not None and isfinite(amount)
                        else None,
                    }
                )
            costs.sort(key=lambda p: (p["cost"] is None, p["cost"] or 0.0))
        result[key] = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "expected_days": expected,
            "days": len(included),
            "hours": len(shared),
            "coverage_pct": round(100 * len(included) / expected, 1)
            if expected
            else None,
            "costs": costs,
            "reason": blocked or (None if shared else "no_complete_days"),
        }
    return result
