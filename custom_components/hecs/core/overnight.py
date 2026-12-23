# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Learn how much of a cheap top-up still earns its keep after peak ends."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import ceil, isfinite

from .planner import Slot

HOUR = 3600


@dataclass(frozen=True)
class Night:
    """Stored kWh needed through peak, then through each following hour."""

    ago: int
    needs: tuple[float, ...]


@dataclass(frozen=True)
class Evidence:
    """Incremental value under the current tariff, never a measured saving."""

    extra_kwh: float = 0.0
    tested: int = 0
    gain: float = 0.0
    until: datetime | None = None


def rates_until_cheap(
    slots: Sequence[Slot], edge: int, end: int
) -> tuple[list[float], datetime | None]:
    """Require a visible next cheap block, with one fixed rate per ledger hour."""
    start = slots[edge].start
    rates = [slots[edge].buy]
    for i in range(end, len(slots)):
        s = slots[i]
        elapsed = s.start.timestamp() - start.timestamp()
        if (
            s.start.utcoffset() != start.utcoffset()
            or elapsed > 24 * HOUR
            or not isfinite(s.buy)
            or s.sell != 0
            or s.peak_kw
            or s.goal_soc
        ):
            break
        if s.buy <= slots[0].buy:
            if len(rates) > 1 and elapsed % HOUR == 0:
                return rates, s.start
            break
        if (
            s.buy > rates[0]
            or i + 1 >= len(slots)
            or not 0 < s.hours <= 1
            or abs(
                slots[i + 1].start.timestamp() - s.start.timestamp() - s.hours * HOUR
            )
            > 0.01
        ):
            break
        if elapsed % HOUR == 0:
            rates.append(s.buy)
        elif rates[-1] != s.buy:
            break
        if elapsed % HOUR + s.hours * HOUR > HOUR + 0.01:
            break
    return [], None


def _value(night: Night, stock: float, prices: Sequence[float]) -> float:
    """Gross avoided cost, counting each additional stored kWh only once."""
    previous = 0.0
    result = 0.0
    for need, price in zip(night.needs, prices, strict=True):
        used = min(stock, need)
        result += (used - previous) * price
        previous = used
    return result


def _choose(
    nights: Sequence[Night], base: float, prices: Sequence[float], cost: float
) -> float:
    """Maximise empirical net value at the breakpoints of the piecewise linear cost."""
    # Every kWh used on a night changes value at an hourly demand boundary.
    # Sweep those boundaries once instead of replaying every possible target.
    changes: dict[float, float] = {}
    for night in nights:
        for i, need in enumerate(night.needs):
            if need > base:
                next_price = prices[i + 1] if i + 1 < len(prices) else 0.0
                changes[need] = changes.get(need, 0.0) + prices[i] - next_price
    slope = sum(changes.values()) - cost * len(nights)
    best = previous = base
    value = best_value = 0.0
    for point, change in sorted(changes.items()):
        value += slope * (point - previous)
        if value > best_value + 1e-8:
            best, best_value = point, value
        previous = point
        slope -= change
    return best


def learn_extension(
    nights: Sequence[Night],
    rates: Sequence[float],
    until: datetime,
    base: float,
    percentile: float,
    buy: float,
    efficiency: float,
    wear: float,
    lookback: int,
    minimum: int,
) -> Evidence:
    """Walk forward on prior complete nights and reject one-off wins.

    Compare buying the peak-only quantity with buying through the next cheap
    period. Both are priced on the SAME held-out household load and solar.
    Extra charge left unused is worth zero. This is a target test, not dispatch.
    """
    prices = [(rate - wear) * efficiency for rate in rates]
    cost = buy / efficiency
    current = [n for n in nights if n.ago <= lookback]
    if len(current) < minimum or max(prices[1:]) <= cost:
        return Evidence()
    gains = []
    for test in current:
        older = [n for n in nights if test.ago < n.ago <= test.ago + lookback]
        if len(older) < minimum:
            continue
        rank = min(len(older), ceil((len(older) + 1) * percentile))
        floor = sorted(n.needs[0] for n in older)[rank - 1]
        candidate = _choose(older, floor, prices, cost)
        gains.append(
            _value(test, candidate, prices)
            - _value(test, floor, prices)
            - (candidate - floor) * cost
        )
    gain = sum(gains)
    # One unusual high-demand night must not pay for a habit of overbuying.
    if len(gains) < minimum or gain - max(gains) <= 1e-8:
        return Evidence(tested=len(gains), gain=gain, until=until)
    target = _choose(current, base, prices, cost)
    return Evidence(target - base, len(gains), gain, until)
