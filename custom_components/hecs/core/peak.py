# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Estimate stored kWh for an expensive period from earlier, complete local days."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from math import ceil, isfinite

from .battery import BatterySpec
from .ledger import HourRow
from .planner import Limits, Slot

LOOKBACK_DAYS = 14
MIN_DAYS = 7
HOUR = 3600


@dataclass(frozen=True)
class PeakTarget:
    """An optional goal for the end of the preceding low-price slot."""

    slot: int
    target_soc: float
    percentile: float
    days: int
    risk_kwh: float
    forecast_kwh: float


def required_energy(
    net: Sequence[tuple[float, float]], spec: BatterySpec, reserve_soc: float = 0.0
) -> float:
    """Starting stored energy to cover deficits, before adding reserve.

    Iterate backwards. A later sunny hour cannot pay an earlier deficit.
    Energy above the discharge power limit must come from elsewhere.
    """
    floor = max(spec.min_soc, reserve_soc)
    usable = max(0.0, (spec.max_soc - floor) * spec.capacity / 100)
    need = 0.0
    for kwh, hours in reversed(net):
        if kwh > 0:
            # Even a full battery cannot carry more across this boundary.
            # Cap here, before accounting for earlier solar that can refill it.
            need = min(
                usable, need + min(kwh, spec.max_discharge * hours) / spec.one_way
            )
        else:
            need = max(0.0, need - min(-kwh, spec.max_charge * hours) * spec.one_way)
    return need


def peak_target(
    slots: Sequence[Slot],
    rows: Mapping[int, HourRow],
    spec: BatterySpec,
    limits: Limits,
    *,
    exclude_flexible: bool = True,
    exclude_cars: bool | None = None,
) -> PeakTarget | None:
    """Consider one cheap-to-peak transition with a complete, comparable history.

    The price ratio estimates how often the last stored unit must be useful.
    This is a planning heuristic. It never changes actuator permissions.
    """
    if (
        len(slots) < 3
        or not limits.allow_grid_charge
        or limits.peak_cost
        or limits.allow_export
        or limits.storm_soc
        or not all(
            isfinite(v)
            for v in (
                spec.capacity,
                spec.max_charge,
                spec.max_discharge,
                spec.round_trip,
                spec.min_soc,
                spec.max_soc,
                limits.reserve_soc,
                limits.wear,
                limits.import_kw,
            )
        )
        or not 0 < spec.round_trip <= 1
        or not 0 <= spec.min_soc < spec.max_soc <= 100
        or not 0 <= limits.reserve_soc <= 100
        or spec.capacity <= 0
        or spec.max_charge <= 0
        or spec.max_discharge <= 0
        or limits.import_kw <= 0
        or limits.wear < 0
    ):
        return None
    cheap = slots[0].buy
    edge = next((i for i, s in enumerate(slots) if s.buy != cheap), None)
    if not edge or cheap < 0 or not isfinite(cheap):
        return None
    peak = slots[edge].buy
    end = next((i for i in range(edge + 1, len(slots)) if slots[i].buy != peak), None)
    if not end or not isfinite(peak) or peak <= cheap or peak <= limits.wear:
        return None
    now = slots[0].start.timestamp()
    if any(
        s.goal_soc or s.peak_kw or s.sell != 0 or s.buy > peak or not isfinite(s.buy)
        for s in slots
        if s.start.timestamp() < now + 24 * HOUR
    ):
        return None
    start, finish = slots[edge].start, slots[end].start
    if (
        start.tzinfo is None
        or finish.tzinfo is None
        or start.utcoffset() != finish.utcoffset()
    ):
        return None
    if (
        start.date() != slots[end - 1].start.date()
        or start.timestamp() - now > 12 * HOUR
    ):
        return None
    if any(int(x.timestamp()) % HOUR or x.microsecond for x in (start, finish)):
        return None
    duration = int(finish.timestamp() - start.timestamp()) // HOUR
    if not 1 <= duration <= 12:
        return None
    for i, s in enumerate(slots[:end]):
        if (
            s.hours <= 0
            or s.hours > 1
            or s.goal_soc
            or s.peak_kw
            or (i < edge and s.may_charge is False)
            or not all(isfinite(v) and v >= 0 for v in (s.load, s.pv, s.hours, s.sell))
            or abs(
                slots[i + 1].start.timestamp() - s.start.timestamp() - s.hours * HOUR
            )
            > 0.01
        ):
            return None
    # Costs are per delivered AC kWh. The opportunity cost of using solar
    # changes this approximation when a home is paid for exports.
    if any(s.sell > 0 for s in slots[:end]):
        return None
    percentile = 1.0 - cheap / (spec.one_way**2 * (peak - limits.wear))
    if not 0 < percentile <= 1:
        return None
    if exclude_cars is None:
        exclude_cars = exclude_flexible
    samples = []
    for days in range(1, LOOKBACK_DAYS + 1):
        previous = start - timedelta(days=days)
        stamp = int(previous.timestamp())
        if stamp % HOUR or stamp + duration * HOUR > now:
            continue
        if (
            previous + timedelta(hours=duration)
        ).timestamp() != stamp + duration * HOUR:
            continue
        net = []
        for t in range(stamp, stamp + duration * HOUR, HOUR):
            r = rows.get(t)
            if (
                r is None
                or r.ts != t
                or not r.complete
                or r.seconds > HOUR + 1
                or r.unusual_s
                or not all(
                    isfinite(v) and v >= 0
                    for v in (r.pv, r.load, r.ev, r.flex, r.seconds)
                )
            ):
                break
            load = (
                r.load
                - (r.flex if exclude_flexible else 0)
                - (r.ev if exclude_cars else 0)
            )
            net.append((max(load, 0.0) - r.pv, 1.0))
        if len(net) == duration:
            samples.append(required_energy(net, spec, limits.reserve_soc))
    n = len(samples)
    if n < MIN_DAYS:
        return None
    rank = min(n, ceil((n + 1) * percentile))
    risk = sorted(samples)[rank - 1]
    forecast = required_energy(
        [(s.load - s.pv, s.hours) for s in slots[edge:end]], spec, limits.reserve_soc
    )
    floor = max(spec.min_soc, limits.reserve_soc)
    if floor >= spec.max_soc or max(risk, forecast) <= 0:
        return None
    target = min(spec.max_soc, floor + 100 * max(risk, forecast) / spec.capacity)
    return PeakTarget(edge - 1, target, percentile, n, risk, forecast)
