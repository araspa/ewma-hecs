# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A local monthly allowance for scheduled AI requests.

Reserve an attempt before the provider can see it. A timeout may still be billed.
Keep dated prices for the rolling comparison and aggregate older requests.
A missing price is distinct from a known free call.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from math import isfinite
from typing import Any, Literal

from ..const import (
    CONF_AI_BUDGET,
    CONF_AI_CALL_COST,
    CONF_AI_FREE,
    CONF_AI_MONTHLY_CALLS,
)

Job = Literal["forecast", "review"]
HISTORY_DAYS = 93


def _amount(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("Expected a number")
    if not isfinite(value) or not 0 <= value <= 1e200:
        raise ValueError("Invalid amount")
    return float(value)


def _sum(costs: list[float | None]) -> Decimal | None:
    if None in costs:
        return None
    return sum((Decimal(str(cost)) for cost in costs), Decimal(0))


def _limits(options: Mapping[str, Any]) -> tuple[int, float, float, bool]:
    """Apply the setup form's limits even to restored or imported options."""
    count = _amount(options.get(CONF_AI_MONTHLY_CALLS, 31))
    price = _amount(options.get(CONF_AI_CALL_COST, 0))
    cap = _amount(options.get(CONF_AI_BUDGET, 0))
    free = options.get(CONF_AI_FREE, False)
    if (
        not count.is_integer()
        or count > 100
        or max(price, cap) > 1_000_000
        or not isinstance(free, bool)
        or (price and free)
    ):
        raise ValueError("Invalid allowance")
    return int(count), price, cap, free


@dataclass(slots=True)
class AIUsage:
    """Requests by local date and kind. Changing a provider never resets them."""

    _receipts: dict[str, float | None] = field(default_factory=dict)
    _prior_calls: int = 0
    _prior_cost: float | None = 0.0
    _damaged: bool = False

    @classmethod
    def load(cls, raw: Any) -> AIUsage:
        """Restore reservations. Only an absent record is an empty allowance."""
        if raw is None:
            return cls()
        try:
            raw_count = raw["prior_calls"]
            raw_cost = raw["prior_cost"]
            records = raw["receipts"]
            if (
                type(raw_count) is not int
                or raw_count < 0
                or not isinstance(records, dict)
                or len(records) > 2 * (HISTORY_DAYS + 2)
            ):
                return cls(_damaged=True)
            result = cls(
                _prior_calls=raw_count,
                _prior_cost=None if raw_cost is None else _amount(raw_cost),
            )
            for name, value in records.items():
                stamp, job = name.split("/")
                if date.fromisoformat(stamp).isoformat() != stamp or job not in (
                    "forecast",
                    "review",
                ):
                    return cls(_damaged=True)
                result._receipts[name] = None if value is None else _amount(value)
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            return cls(_damaged=True)
        return result

    def dump(self) -> dict[str, Any]:
        """Return a JSON snapshot with no prompts, credentials or identities."""
        if self._damaged:
            return {"damaged": True}
        return {
            "prior_calls": self._prior_calls,
            "prior_cost": self._prior_cost,
            "receipts": self._receipts.copy(),
        }

    def status(self, today: date, options: Mapping[str, Any]) -> dict[str, Any]:
        """Summarise both limits using the price at the time of each attempt."""
        month = today.isoformat()[:7]
        latest = max(self._receipts, default="")
        current = [v for k, v in self._receipts.items() if k[:7] == month]
        calls = len(current)
        costs = list(self._receipts.values())
        spend = _sum(current)
        total = _sum([self._prior_cost, *costs])
        reason = None
        try:
            limit, price, cap, free = _limits(options)
        except (OverflowError, TypeError, ValueError):
            limit = 0
            price = cap = 0.0
            free = False
            reason = "Check the AI request limits."
        known = price > 0 or free
        remaining = max(0, limit - calls)
        if self._damaged:
            reason = (
                "The saved AI request count could not be read, so no AI requests are "
                "sent. Restore a Home Assistant backup from before this happened. "
                "Removing HECS and adding it again also works, but that deletes its "
                "settings and all it learned."
            )
        elif latest[:10] > today.isoformat():
            reason = "Check the date before sending another request."
        elif not remaining:
            reason = reason or "Monthly AI request limit reached."
        elif cap and (not known or spend is None):
            reason = "A price is missing for this month's AI requests."
        elif cap and spend is not None:
            # At most 100 iterations, including sub-cent prices with exact ties.
            while remaining and spend + remaining * Decimal(str(price)) > Decimal(
                str(cap)
            ):
                remaining -= 1
            if not remaining:
                reason = "Estimated AI spending limit reached."
        return {
            "month": month,
            "calls": None if self._damaged else calls,
            "call_limit": limit,
            "call_cost": price if known else None,
            "estimated_cost": float(spend)
            if spend is not None and not self._damaged
            else None,
            "cost_limit": cap,
            "remaining_calls": 0 if reason else remaining,
            "blocked_reason": reason,
            "total_calls": None if self._damaged else self._prior_calls + len(costs),
            "total_estimated_cost": float(total)
            if total is not None and not self._damaged
            else None,
        }

    def window_cost(self, today: date, days: int) -> float | None:
        """Estimated cost for completed days, including reviews and failed attempts."""
        if self._damaged or not 0 < days <= HISTORY_DAYS:
            return None
        first = (today - timedelta(days=days)).isoformat()
        end = today.isoformat()
        costs = [v for k, v in self._receipts.items() if first <= k[:10] < end]
        total = _sum(costs)
        return float(total) if total is not None and costs else None

    def latest(self) -> dict[str, str]:
        """The day of the last request of each kind, whatever came of it."""
        return {key[11:]: key[:10] for key in sorted(self._receipts)}

    def comparison_cost(
        self, today: date, days: int, earlier: Mapping[str, str] | None = None
    ) -> float | None:
        """Match fees to the local day forecast or reviewed, including failures.

        `earlier` holds the day of the last request of each kind from before the
        comparison. Requests up to then are left out.
        """
        if self._damaged or not 0 < days <= HISTORY_DAYS:
            return None
        first = today - timedelta(days=days)
        one = timedelta(days=1)
        # Tomorrow's forecast is sent the evening before. A review is requested
        # after midnight, so this morning's fee belongs to yesterday's result.
        start = {
            "forecast": (first - one).isoformat(),
            "review": (first + one).isoformat(),
        }
        end = {
            "forecast": (today - one).isoformat(),
            "review": (today + one).isoformat(),
        }
        costs = [
            fee
            for key, fee in self._receipts.items()
            if start[key[11:]] <= key[:10] < end[key[11:]]
            and key[:10] > (earlier or {}).get(key[11:], "")
        ]
        total = _sum(costs)
        return float(total) if total is not None and costs else None

    def reserved(self, today: date, job: Job) -> bool:
        """Whether the job already had its one attempt for the current date."""
        return f"{today.isoformat()}/{job}" in self._receipts

    def reserve(self, today: date, job: Job, options: Mapping[str, Any]) -> bool:
        """Record a single attempt. Persist this snapshot before sending."""
        if self.reserved(today, job):
            return False
        state = self.status(today, options)
        if state["blocked_reason"]:
            return False
        # The oldest forecast in the comparison was sent one day earlier.
        oldest = (today - timedelta(days=HISTORY_DAYS + 1)).isoformat()
        stale = [k for k in self._receipts if k[:10] < oldest]
        if stale:
            total = _sum([self._prior_cost, *(self._receipts.pop(k) for k in stale)])
            self._prior_cost = float(total) if total is not None else None
            self._prior_calls += len(stale)
        self._receipts[f"{today.isoformat()}/{job}"] = state["call_cost"]
        return True
