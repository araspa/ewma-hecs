# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS would have saved over the last weeks, from the meter history.

The history is replayed hour by hour twice: once as the house really ran, and once
with the battery run by the HECS plan. Each day is planned 48 hours ahead with the
real sun and use of those hours, so the plan knows the future exactly. That makes
the result the most the plan could have saved, and the note says so.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise
from math import isfinite

from .allowance import Used
from .battery import BatterySpec
from .ewma import clamp
from .ledger import HourRow
from .planner import Limits, Slot, plan_battery
from .savings import Clock, _energy_before, planned_rates
from .tariff import Tariff

HOUR = 3600  # seconds between the starts of two hours in a row
AHEAD = 48  # hours each day's plan looks ahead
START_SOC = 50.0  # percent, the level used when the history does not show it
SHORT_DAY, LONG_DAY = 23, 25  # hours in a day when clocks change
LITTLE = 0.01  # a saving under 1% of the bill is too small to matter
PLACES = 4  # money per day is kept to a hundredth of a cent
NOTE = (  # how far to trust the result
    "This estimates the saving if the day's sun and use were known ahead. "
    "Real forecasts are never perfect."
)
NOTE_WEAR = (
    " The comparison includes the difference in battery wear at the configured rate."
)
NOTE_LITTLE = " On this plan and this house there was little to gain."  # small saving


@dataclass(frozen=True)
class Replay:
    """The last weeks, as run and as HECS would have run them."""

    days: int  # whole days replayed
    actual: float  # what those days cost, from the meters
    planned: float  # HECS energy cost with inventory and incremental wear
    saved: float  # actual - planned (can be negative)
    per_day: tuple[tuple[date, float, float], ...]  # (day, actual, planned)
    best_day: tuple[date, float] | None  # the day with the largest saving
    note: str  # one plain sentence on how far to trust it


def replay(
    rows: Sequence[HourRow],
    tariff: Tariff,
    clock: Clock,
    spec: BatterySpec,
    limits: Limits,
    *,
    min_days: int = 7,
    stopped: Callable[[], bool] = lambda: False,
    sales_stop: bool = False,
) -> Replay | None:
    """Replay whole days of history as run and as planned, or None if too few.

    `stopped` is asked before each day. A yes ends the work with None: HECS is
    stopping, so nobody waits for this answer any more. `sales_stop` says that HECS
    stops the selling while it costs money, so the planned days sell nothing then.
    """
    if spec.capacity <= 0 or not isfinite(limits.wear) or limits.wear < 0:
        return None
    days = _whole_days(rows, clock)
    if limits.wear:
        days = [
            (day, hours)
            for day, hours in days
            if all(isfinite(r.batt_out) and r.batt_out >= 0 for r in hours)
        ]
    if tariff.live:
        days = [
            (day, hours)
            for day, hours in days
            if all(r.price_in is not None and r.price_out is not None for r in hours)
        ]
    if not days or len(days) < min_days:
        return None
    per_day: list[tuple[date, float, float]] = []
    for run in _runs(days):
        found = _replay_run(run, tariff, clock, spec, limits, stopped, sales_stop)
        if found is None:
            return None
        per_day += found
    actual = round(sum(d[1] for d in per_day), PLACES)
    planned = round(sum(d[2] for d in per_day), PLACES)
    saved = round(actual - planned, PLACES)
    best = max(per_day, key=lambda d: d[1] - d[2])
    gain = round(best[1] - best[2], PLACES)
    little = saved <= 0 or saved < LITTLE * abs(actual)
    return Replay(
        days=len(per_day),
        actual=actual,
        planned=planned,
        saved=saved,
        per_day=tuple(per_day),
        best_day=(best[0], gain) if gain > 0 else None,
        note=NOTE
        + (NOTE_LITTLE if little else "")
        + (NOTE_WEAR if limits.wear else ""),
    )


def _whole_days(
    rows: Sequence[HourRow], clock: Clock
) -> list[tuple[date, list[HourRow]]]:
    """Local days that have every hour, in order. A broken day is left out."""
    by_ts = {row.ts: row for row in rows}
    days: dict[date, list[HourRow]] = {}
    for ts in sorted(by_ts):
        days.setdefault(clock(ts).date(), []).append(by_ts[ts])
    return [(day, hours) for day, hours in days.items() if _whole(hours, clock)]


def _whole(hours: list[HourRow], clock: Clock) -> bool:
    """Whether one local day's rows cover it from midnight to midnight, all complete."""
    if not SHORT_DAY <= len(hours) <= LONG_DAY:
        return False
    if clock(hours[0].ts).hour != 0 or clock(hours[-1].ts).hour != 23:
        return False
    if any(b.ts - a.ts != HOUR for a, b in pairwise(hours)):
        return False
    return all(row.complete for row in hours)


def _runs(
    days: list[tuple[date, list[HourRow]]],
) -> list[list[tuple[date, list[HourRow]]]]:
    """Whole days split where one does not run straight into the next."""
    runs: list[list[tuple[date, list[HourRow]]]] = []
    for day in days:
        if runs and day[1][0].ts - runs[-1][-1][1][-1].ts == HOUR:
            runs[-1].append(day)
        else:
            runs.append([day])
    return runs


def _replay_run(
    run: list[tuple[date, list[HourRow]]],
    tariff: Tariff,
    clock: Clock,
    spec: BatterySpec,
    limits: Limits,
    stopped: Callable[[], bool],
    sales_stop: bool,
) -> list[tuple[date, float, float]] | None:
    """(day, actual, planned) for each day of one unbroken run, None when stopped."""
    rows = [row for _, hours in run for row in hours]
    slots = []
    for row in rows:
        buy, sell, tier = planned_rates(row, tariff, clock)
        slot = Slot(clock(row.ts), 1.0, row.pv, row.load, buy, sell, tier=tier)
        slots.append(replace(slot, stopped=sales_stop and sell < 0))
    start = _energy_before(rows[0], spec)
    energy = spec.capacity * START_SOC / 100 if start is None else start
    found = []
    first = 0
    carry = 0.0
    used = Used()  # the real house's daily limits
    for day, hours in run:
        if stopped():
            return None
        today = slots[first : first + len(hours)]
        actual = sum(
            row.grid_in * slot.buy
            - row.grid_out * slot.sell
            + used.charge(slot.tier, row.grid_in)
            for row, slot in zip(hours, today, strict=True)
        )
        planned, energy = _planned_day(slots, first, len(hours), energy, spec, limits)
        # Keep the metered bill as the reference. _planned_day already charges
        # for simulated discharge, so deduct the wear the actual house incurred.
        if limits.wear:
            planned -= limits.wear * sum(row.batt_out for row in hours)
        # Taking energy that the real house kept is not a saving. Settle the
        # difference at replacement cost and reverse yesterday's credit once.
        end_soc = hours[-1].soc
        if end_soc is not None:
            real = spec.capacity * clamp(end_soc, 0.0, 100.0) / 100
            worth = max(min(s.buy for s in today), 0.0) / spec.one_way
            credit = (energy - real) * worth
            planned += carry - credit
            carry = credit
        found.append((day, round(actual, PLACES), round(planned, PLACES)))
        first += len(hours)
    return found


def _planned_day(
    slots: list[Slot],
    first: int,
    hours: int,
    energy: float,
    spec: BatterySpec,
    limits: Limits,
) -> tuple[float, float]:
    """(cost, energy at the end) of one day carried out as planned at its start."""
    soc = clamp(100 * energy / spec.capacity, 0.0, 100.0)
    plan = plan_battery(slots[first : first + AHEAD], soc, spec, limits)
    cost = 0.0
    for slot in plan.slots[:hours]:
        # These exact AC flows already include taper and curtailment. Applying
        # the rounded average kW as a fraction of the initial rate tapers twice.
        net = slot.pv + slot.grid_in - slot.grid_out - slot.load - slot.lost
        discharged = max(-net, 0.0)
        energy += max(net, 0.0) * spec.one_way - discharged / spec.one_way
        cost += (
            slot.grid_in * slot.buy
            - slot.grid_out * slot.sell
            + limits.wear * discharged
        )
    return cost, energy
