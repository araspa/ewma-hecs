# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Price two day-ahead battery schedules against the same metered day.

Capture the unadjusted local forecast before asking the provider. No actuals are
used for planning. This estimates the value of a forecast change under a fixed
policy, not the saving achieved by a live, continuously replanned controller.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

from .battery import BatterySpec
from .ledger import FULL_HOUR_S, HourRow
from .opinion import MOST_WEIGHT, factor
from .planner import Limits, Plan, Slot, plan_battery, step

HOUR = 3600
MAX_SLOTS = 50  # a long clock-change day in half hours
MAX_INPUT = 1_000_000  # reject corrupt or runaway meter and tariff values


@dataclass(frozen=True)
class TrialResult:
    """Modelled variable costs including wear and closing energy, before AI fees.

    Positive saved means the challenger was cheaper. Adjustment is the signed
    closing energy credit in its favour and is already included in saved.
    """

    local_cost: float
    ai_cost: float
    saved: float
    local_end_kwh: float
    ai_end_kwh: float
    adjustment: float


@dataclass(frozen=True)
class _Day:
    start: int
    hours: int
    slots: tuple[Slot, ...]
    spec: BatterySpec
    limits: Limits
    soc: float


def _number(value: object, low: float = 0, high: float = MAX_INPUT) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and low <= value <= high
    )


def capture(
    slots: Sequence[Slot],
    start: datetime,
    spec: BatterySpec,
    limits: Limits,
    soc: float,
) -> dict[str, Any] | None:
    """Freeze one complete local day at the fixed tariff and projected opening SoC.

    Use midnight in the site's time zone. The hourly ledger cannot resolve
    fractional UTC hour boundaries or half-hour demand charges.
    """
    if start.tzinfo is None or start.time() != time() or len(slots) > 200:
        return None
    first = int(start.timestamp())
    end = int((start + timedelta(days=1)).timestamp())
    intervals = [
        [
            s.start.timestamp(),
            s.hours,
            s.pv,
            s.load,
            s.buy,
            s.sell,
            s.goal_soc,
            s.economic_goal_soc,
            s.may_charge,
        ]
        for s in slots
        if s.start.tzinfo is not None and first <= s.start.timestamp() < end
    ]
    data = {
        "version": 1,
        "start": first,
        "hours": (end - first) // HOUR,
        "slots": intervals,
        "spec": {**asdict(spec), "taper": list(spec.taper)},
        "limits": asdict(limits),
        "soc": soc,
    }
    if (end - first) % HOUR or _restore(data) is None:
        return None
    return data


def _restore(data: object) -> _Day | None:
    """Untrusted storage must never fill a missing rate or relax a limit."""
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
    ):
        return None
    start, hours = data.get("start"), data.get("hours")
    raw, rules = data.get("spec"), data.get("limits")
    saved, soc = data.get("slots"), data.get("soc")
    if (
        type(start) is not int
        or not 0 < start < 32_503_680_000
        or start % HOUR
        or type(hours) is not int
        or hours not in (23, 24, 25)
        or not isinstance(raw, dict)
        or raw.keys() != BatterySpec.__dataclass_fields__.keys()
        or not isinstance(rules, dict)
        or rules.keys() != Limits.__dataclass_fields__.keys()
        or not isinstance(saved, list)
        or not hours <= len(saved) <= MAX_SLOTS
    ):
        return None
    taper = raw["taper"]
    if (
        not isinstance(taper, list)
        or len(taper) > 20
        or not all(_number(v) for v in taper)
        or not all(_number(v) for key, v in raw.items() if key != "taper")
        or not all(
            type(v) is bool if k.startswith("allow_") else _number(v)
            for k, v in rules.items()
        )
    ):
        return None
    spec = BatterySpec(**{**raw, "taper": tuple(taper)})
    limits = Limits(**rules)
    if (
        spec.capacity < 0.01
        or spec.max_charge <= 0
        or spec.max_discharge <= 0
        or not 0.5 <= spec.round_trip <= 1
        or not max(spec.min_soc, limits.reserve_soc) < spec.max_soc <= 100
        or soc is None
        or not _number(soc, max(spec.min_soc, limits.reserve_soc), spec.max_soc)
        or limits.peak_cost
        or limits.storm_soc
    ):
        return None
    next_ts = start
    slots = []
    for record in saved:
        if not isinstance(record, list) or len(record) != 9:
            return None
        ts, duration, pv, load, buy, sell, goal, economic, may = record
        if (
            ts != next_ts
            or not _number(duration, 0.5, 1)
            or duration not in (0.5, 1)
            or (duration == 1 and next_ts % HOUR)
            or not _number(pv)
            or not _number(load)
            or not _number(buy, -MAX_INPUT)
            or not _number(sell, -MAX_INPUT)
            or not _number(goal, 0, spec.max_soc)
            or not _number(economic, 0, spec.max_soc)
            or (may is not None and type(may) is not bool)
        ):
            return None
        slots.append(
            Slot(
                datetime.fromtimestamp(next_ts, UTC),
                duration,
                pv,
                load,
                buy,
                sell,
                goal_soc=goal,
                economic_goal_soc=economic,
                may_charge=may,
            )
        )
        next_ts += int(duration * HOUR)
    if next_ts != start + hours * HOUR:
        return None
    return _Day(start, hours, tuple(slots), spec, limits, soc)


def _observed(day: _Day, rows: Sequence[HourRow]) -> list[Slot] | None:
    """Preserve whole-site demand, including any EVs, in both scenarios."""
    if len(rows) != day.hours:
        return None
    actual = []
    for slot in day.slots:
        index = (int(slot.start.timestamp()) - day.start) // HOUR
        row = rows[index]
        if (
            row.ts != day.start + index * HOUR
            or not _number(row.seconds, FULL_HOUR_S, HOUR + 0.0001)
            or not _number(row.load)
            or not _number(row.pv)
        ):
            return None
        # A live/event rate differing from the frozen one invalidates the pair.
        for rate, expected in ((row.price_in, slot.buy), (row.price_out, slot.sell)):
            if rate is not None and (
                not _number(rate, -MAX_INPUT) or abs(rate - expected) > 0.0001
            ):
                return None
        # No sub-hour samples are inferred from either forecast.
        actual.append(replace(slot, pv=row.pv * slot.hours, load=row.load * slot.hours))
    return actual


def _settle(
    day: _Day, plan: Plan, actual: Sequence[Slot]
) -> tuple[float, float] | None:
    """Apply only the planned operation and kW request to the realised net load."""
    spec, limits = day.spec, day.limits
    energy = spec.capacity * day.soc / 100
    cost = 0.0
    if len(plan.slots) != len(actual):
        return None
    for request, slot in zip(plan.slots, actual, strict=True):
        room = spec.charge_room(energy, slot.hours)
        fraction = min(1.0, request.charge_kw * slot.hours / room) if room else 0.0
        energy, bought, sold, _, discharged = step(
            slot, 0.0, energy, request.action, fraction, spec, limits
        )
        if (
            bought > limits.import_kw * slot.hours + 1e-8
            or energy < spec.capacity * slot.goal_soc / 100 - 1e-8
        ):
            return None
        cost += bought * slot.buy - sold * slot.sell + discharged * limits.wear
    return cost, energy


def evaluate(
    snapshot: object,
    solar: float,
    load: float,
    rows: Sequence[HourRow],
    *,
    sales_stop: bool = False,
) -> TrialResult | None:
    """Compare a fixed maximum eligible blend with the original evening forecast.

    The challenger uses the normal forecast caps even during a compare-only trial.
    Its weight is fixed before scoring so closeness today cannot rewrite either
    plan. The battery is the only flexible resource in this comparison.

    `sales_stop` says that HECS stops the selling while it costs money. Neither plan
    then sells at a price below zero, as in `savings.what_if`.
    """
    day = _restore(snapshot)
    if day is None or not _number(solar, 0, 500) or not _number(load, 0, 500):
        return None
    if sales_stop:
        slots = tuple(replace(s, stopped=s.sell < 0) for s in day.slots)
        day = replace(day, slots=slots)
    actual = _observed(day, rows)
    if actual is None:
        return None
    sun = factor(MOST_WEIGHT, solar, sum(s.pv for s in day.slots))
    use = factor(MOST_WEIGHT, load, sum(s.load for s in day.slots))
    challenger = [replace(s, pv=s.pv * sun, load=s.load * use) for s in day.slots]
    local_plan = plan_battery(day.slots, day.soc, day.spec, day.limits)
    ai_plan = plan_battery(challenger, day.soc, day.spec, day.limits)
    local = _settle(day, local_plan, actual)
    ai = _settle(day, ai_plan, actual)
    if local is None or ai is None:
        return None
    # As in the history replay, a kWh left in storage offsets its replacement
    # cost. A negative import rate is never a penalty for keeping charge.
    worth = max(min(s.buy for s in day.slots), 0.0) / day.spec.one_way
    opening = day.spec.capacity * day.soc / 100
    local_cost = round(local[0] + (opening - local[1]) * worth, 8)
    ai_cost = round(ai[0] + (opening - ai[1]) * worth, 8)
    return TrialResult(
        local_cost,
        ai_cost,
        local_cost - ai_cost,
        local[1],
        ai[1],
        (ai[1] - local[1]) * worth,
    )
