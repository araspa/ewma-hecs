# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS would have saved over the last weeks, from the meter history.

The history is replayed hour by hour twice: once as the house really ran, and once
with the battery run by the HECS plan. Each day is planned 48 hours ahead with the
real sun and use of those hours, so the plan knows the future exactly. That makes
the result the most the plan could have saved, and the note says so.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from .battery import BatterySpec
from .ewma import clamp
from .ledger import HourRow
from .planner import CHARGE, Limits, Slot, plan_battery, step
from .savings import Clock, _energy_before, hour_rates, row_rates
from .tariff import Tariff

HOUR = 3600  # seconds between the starts of two hours in a row
AHEAD = 48  # hours each day's plan looks ahead
START_SOC = 50.0  # percent, the level used when the history does not show it
SHORT_DAY, LONG_DAY = 23, 25  # hours in a day when clocks change
LITTLE = 0.01  # a saving under 1% of the bill is too small to matter
PLACES = 4  # money per day is kept to a hundredth of a cent
TINY = 1e-9  # kW, keeps a battery that takes nothing from dividing by zero
NOTE = (  # how far to trust the result
    "This uses the real sun and use of each day as if they were known ahead, so it "
    "is the most the plan could have saved. Real forecasts are never perfect."
)
NOTE_LITTLE = " On this plan and this house there was little to gain."  # small saving


@dataclass(frozen=True)
class Replay:
    """The last weeks, as run and as HECS would have run them."""

    days: int  # whole days replayed
    actual: float  # what those days cost, from the meters
    planned: float  # what they would have cost with the HECS plan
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
) -> Replay | None:
    """Replay whole days of history as run and as planned, or None if too few."""
    if spec.capacity <= 0:
        return None
    runs = _runs(_whole_days(rows, clock))
    if sum(len(run) for run in runs) < min_days:
        return None
    per_day: list[tuple[date, float, float]] = []
    for run in runs:
        per_day += _replay_run(run, tariff, clock, spec, limits)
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
        note=NOTE + (NOTE_LITTLE if little else ""),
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


def _rates(row: HourRow, tariff: Tariff, clock: Clock) -> tuple[float, float]:
    """Buying and selling price of an hour, the same way savings.what_if prices it."""
    return (
        row_rates(row, tariff, clock)
        if tariff.live
        else hour_rates(tariff, clock(row.ts))
    )


def _replay_run(
    run: list[tuple[date, list[HourRow]]],
    tariff: Tariff,
    clock: Clock,
    spec: BatterySpec,
    limits: Limits,
) -> list[tuple[date, float, float]]:
    """(day, actual, planned) for each day of one unbroken run."""
    rows = [row for _, hours in run for row in hours]
    slots = []
    for row in rows:
        buy, sell = _rates(row, tariff, clock)
        slots.append(Slot(clock(row.ts), 1.0, row.pv, row.load, buy, sell))
    start = _energy_before(rows[0], spec)
    energy = spec.capacity * START_SOC / 100 if start is None else start
    found = []
    first = 0
    for day, hours in run:
        actual = sum(
            row.grid_in * slot.buy - row.grid_out * slot.sell
            for row, slot in zip(hours, slots[first : first + len(hours)], strict=True)
        )
        planned, energy = _planned_day(slots, first, len(hours), energy, spec, limits)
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
    for slot, planned in zip(slots[first : first + hours], plan.slots, strict=False):
        fraction = 0.0
        if planned.action == CHARGE:
            rate = max(spec.charge_limit(energy), TINY)
            fraction = clamp(planned.charge_kw / rate, 0.0, 1.0)
        energy, grid_in, grid_out, _, discharged = step(
            slot, 0.0, energy, planned.action, fraction, spec, limits
        )
        cost += grid_in * slot.buy - grid_out * slot.sell + limits.wear * discharged
    return cost, energy
