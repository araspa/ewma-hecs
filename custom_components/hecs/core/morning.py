# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A solar-backed overnight EV allowance. No commands or persisted state."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import isfinite

from .battery import BatterySpec
from .ev import FEED_KEEP_KWH, IMPORT_STOP_S, START_HOLD_S
from .planner import SELF_USE, PlanSlot

_HOUR = 3600
_MAX_AGE = 300  # one planning interval
_TICK = 30  # allow for the decision and the next measured response
_INCOMPLETE = "Waiting for a complete, fresh battery and solar plan"


@dataclass(frozen=True)
class MorningBudget:
    """Power at the charger and the conservative usable AC energy."""

    kw: float
    reason: str
    spare_kwh: float = 0.0


def _finite(*values: float) -> bool:
    return all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x)
        for x in values
    )


def _window(
    now: datetime, departure: datetime | None
) -> tuple[float, float, float] | None:
    """Local deadlines, but elapsed time on the UTC timeline across clock changes."""
    if now.utcoffset() is None or 5 <= now.hour < 22:
        return None
    day = now.date() + timedelta(days=int(now.hour >= 22))
    dawn = datetime.combine(day, time(5), tzinfo=now.tzinfo)
    deadline = dawn.timestamp()
    if departure is not None:
        if departure.utcoffset() is None:
            return None
        deadline = min(deadline, departure.timestamp())
    if deadline <= now.timestamp():
        return None
    return deadline, dawn.timestamp(), dawn.replace(hour=22).timestamp()


def _recharges(
    rows: list[tuple[float, float]],
    spec: BatterySpec,
    start: float,
    floor: float,
    give: float,
) -> bool:
    """Debit the transfer up front. Require a solar refill without buying power."""
    energy = start - give / spec.one_way
    top = spec.capacity * spec.max_soc / 100
    # Returning all the way to the upper limit eliminates the deficit
    # relative to the same home without an EV transfer before the next peak.
    for hours, surplus in rows:
        if surplus <= 0:
            if -surplus > spec.max_discharge * hours:
                return False
            energy += surplus / spec.one_way
            if energy < floor:
                return False
        else:
            room = spec.charge_room(energy, hours)
            energy = min(top, energy + min(room, surplus) * spec.one_way)
            if energy >= top:
                return True
    return False


def morning_budget(
    now: datetime,
    slots: Sequence[PlanSlot],
    spec: BatterySpec,
    *,
    soc: float | None,
    reserve_soc: float,
    margin_kwh: float,
    solar_factor: float,
    load_factor: float,
    max_kw: float,
    min_kw: float,
    needed_kwh: float,
    running: bool = False,
    departure: datetime | None = None,
    start_wait_s: float = START_HOLD_S,
    evening: bool = False,
) -> MorningBudget:
    """Choose the last feasible start before 05:00 or an earlier departure.

    The caller supplies AC energy needed at the charger, a conservative weather
    scenario and live charger limits. For pending starts, pass the remaining
    charger wait time. The caller retains all control permissions.
    """
    window: tuple[float, float, float] | None
    if evening:
        if now.utcoffset() is None or not 15 <= now.hour < 23:
            return MorningBudget(0, "Outside the evening charging window")
        close = datetime.combine(now.date(), time(23), tzinfo=now.tzinfo)
        dawn_at = datetime.combine(
            now.date() + timedelta(days=1), time(5), tzinfo=now.tzinfo
        )
        if departure is not None:
            if departure.utcoffset() is None:
                return MorningBudget(0, _INCOMPLETE)
            close = min(close, departure)
        window = (
            close.timestamp(),
            dawn_at.timestamp(),
            dawn_at.replace(hour=22).timestamp(),
        )
    else:
        window = _window(now, departure)
    if not window:
        return MorningBudget(0, "Outside the overnight charging window")
    deadline, dawn, end = window
    if deadline <= now.timestamp():
        return MorningBudget(0, "Past the charging deadline")
    if (
        soc is None
        or not _finite(
            soc,
            reserve_soc,
            margin_kwh,
            solar_factor,
            load_factor,
            max_kw,
            min_kw,
            needed_kwh,
            start_wait_s,
            spec.capacity,
            spec.max_charge,
            spec.max_discharge,
            spec.min_soc,
            spec.max_soc,
            spec.round_trip,
            *spec.taper,
        )
        or not 0 <= spec.min_soc < spec.max_soc <= 100
        or not 0 <= reserve_soc <= 100
        or not spec.min_soc <= soc <= spec.max_soc
        or min(spec.capacity, spec.max_charge, spec.max_discharge) <= 0
        or not 0.5 <= spec.round_trip <= 1
        or any(rate < 0 for rate in spec.taper)
        or not 0 < solar_factor <= 1 <= load_factor
        or not 0 < min_kw <= max_kw
        or margin_kwh < 0
        or needed_kwh <= 0
        or start_wait_s < 0
        or not slots
    ):
        return MorningBudget(0, _INCOMPLETE)
    stamp = now.timestamp()
    start = spec.capacity * soc / 100
    floor = (
        spec.capacity * max(spec.min_soc, reserve_soc) / 100
        + margin_kwh
        + FEED_KEEP_KWH
    )
    if start <= floor:
        return MorningBudget(0, "Keeping the home battery reserve")
    # Use the actual remaining fraction of the first interval. Ignore night
    # PV, and never extrapolate a missing slot or count a purchased refill.
    rows: list[tuple[float, float]] = []
    possible = 0.0
    present = 0.0
    previous = None
    for slot in slots:
        if slot.start.utcoffset() is None:
            return MorningBudget(0, _INCOMPLETE)
        at = slot.start.timestamp()
        if at >= end:
            break
        if (
            (previous is None and not 0 <= stamp - at <= _MAX_AGE)
            or (previous is not None and abs(at - previous) > 0.01)
            or not _finite(
                slot.hours, slot.pv, slot.load, slot.flex, slot.grid_in, slot.soc
            )
            or not 0 < slot.hours <= 1
            or min(slot.load, slot.pv, slot.flex, slot.grid_in) < 0
            or not 0 <= slot.soc <= 100
        ):
            return MorningBudget(0, _INCOMPLETE)
        previous = at + slot.hours * _HOUR
        if previous <= stamp:
            continue
        if slot.action != SELF_USE or slot.grid_in > 0:
            break
        left = max(at, stamp)
        hours = (min(end, previous) - left) / _HOUR
        load = (slot.load * load_factor + slot.flex) / slot.hours
        sun = slot.pv * solar_factor / slot.hours if at >= dawn else 0.0
        rows.append((hours, (sun - load) * hours))
        if left < deadline:
            rate = min(max_kw, spec.max_discharge - load)
            if rate >= min_kw:
                possible += rate * (min(deadline, previous) - left) / _HOUR
                if left == stamp:
                    present = rate
    if not rows or not _recharges(rows, spec, start, floor, 0.0):
        return MorningBudget(0, "The forecast cannot confirm a solar-only refill")
    # A finite bisection keeps the result on the safe side of the boundary,
    # including the measured reduction in charge rate near full.
    spare, upper = 0.0, (start - floor) * spec.one_way
    for _ in range(18):
        test = (spare + upper) / 2
        if _recharges(rows, spec, start, floor, test):
            spare = test
        else:
            upper = test
    allowance = min(needed_kwh, spare)
    # Leave enough energy for the existing charger stop delay, even if the
    # forecast changes just after an order. A delayed start also needs time.
    rate = min(present, allowance * _HOUR / (IMPORT_STOP_S + _TICK))
    if rate < min_kw or (not running and deadline - stamp <= start_wait_s + _TICK):
        return MorningBudget(
            0, "Too little spare power or time for a safe start", spare
        )
    # Begin the start checks early enough to absorb two control ticks.
    # Re-evaluating an already pending start must use only the remaining wait.
    if (
        not evening
        and not running
        and possible - present * (start_wait_s + 2 * _TICK) / _HOUR > allowance
    ):
        return MorningBudget(0, "Waiting until closer to the morning deadline", spare)
    return MorningBudget(
        rate, "The forecast supports a solar refill after charging", spare
    )
