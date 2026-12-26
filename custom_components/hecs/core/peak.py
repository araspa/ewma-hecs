# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Estimate stored kWh for an expensive period from earlier, complete local days."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import ceil, isfinite
from statistics import median

from .battery import BatterySpec
from .ledger import HourRow
from .overnight import Evidence, Night, learn_extension, rates_until_cheap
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
    overnight: Evidence = field(default_factory=Evidence)
    recent_kwh: float = 0.0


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


def _change(
    slots: Sequence[Slot], i: int, before: float, after: float
) -> datetime | None:
    """The whole local hour inside slot i at which the price went to `after`.

    In a time zone 45 minutes off a whole hour a price changes in the middle of a
    slot, which then has the average of the two prices. None when that does not fit.
    """
    s = slots[i]
    if s.start.minute == 0:
        return None
    change = s.start + timedelta(minutes=60 - s.start.minute)
    first = (change.timestamp() - s.start.timestamp()) / HOUR
    if not 0 < first < s.hours or i + 1 >= len(slots):
        return None
    average = (before * first + after * (s.hours - first)) / s.hours
    return change if abs(s.buy - average) < 1e-6 else None


def _measured_hour(
    rows: Mapping[int, HourRow],
    start: int,
    now: float,
    exclude_flexible: bool,
    exclude_cars: bool,
) -> list[tuple[float, float]] | None:
    """(house use minus sun in kWh, hours) of one past hour, None when not known.

    An hour that starts between two hours of the ledger takes its share of both.
    """
    into = start % HOUR
    net = []
    for t, seconds in ((start - into, HOUR - into), (start - into + HOUR, into)):
        if not seconds:
            continue
        r = rows.get(t)
        if (
            t + HOUR > now
            or r is None
            or r.ts != t
            or not r.complete
            or r.seconds > HOUR + 1
            or r.unusual_s
            or not all(
                isfinite(v) and v >= 0 for v in (r.pv, r.load, r.ev, r.flex, r.seconds)
            )
        ):
            return None
        load = (
            r.load - (r.flex if exclude_flexible else 0) - (r.ev if exclude_cars else 0)
        )
        share = seconds / HOUR
        net.append(((max(load, 0.0) - r.pv) * share, share))
    return net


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
    opened = closed = None
    if edge + 1 < len(slots):
        opened = _change(slots, edge, cheap, slots[edge + 1].buy)
        if opened:
            peak = slots[edge + 1].buy
    end = next((i for i in range(edge + 1, len(slots)) if slots[i].buy != peak), None)
    if not end or not isfinite(peak) or peak <= cheap or peak <= limits.wear:
        return None
    start, finish = opened or slots[edge].start, slots[end].start
    if end + 1 < len(slots):
        closed = _change(slots, end, peak, slots[end + 1].buy)
        if closed:
            finish = closed
            end += 1
    now = slots[0].start.timestamp()
    if any(
        s.goal_soc or s.peak_kw or s.sell != 0 or s.buy > peak or not isfinite(s.buy)
        for s in slots
        if s.start.timestamp() < now + 24 * HOUR
    ):
        return None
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
    # On a whole hour of the ledger, or of the local clock in a zone between hours.
    if any(
        (int(x.timestamp()) % HOUR and (x.minute or x.second)) or x.microsecond
        for x in (start, finish)
    ):
        return None
    duration, rest = divmod(int(finish.timestamp() - start.timestamp()), HOUR)
    if rest or not 1 <= duration <= 12:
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
    yesterday: list[float] = []
    nights: list[Night] = []
    rates: list[float] = []
    until = None
    if not opened and not closed:  # it reads one price for each slot
        rates, until = rates_until_cheap(slots, edge, end)
    hours = duration + max(0, len(rates) - 1)
    for days in range(1, (2 if rates else 1) * LOOKBACK_DAYS + 1):
        previous = start - timedelta(days=days)
        stamp = int(previous.timestamp())
        if stamp + duration * HOUR > now:
            continue
        if (
            previous + timedelta(hours=duration)
        ).timestamp() != stamp + duration * HOUR:
            continue
        net: list[tuple[float, float]] = []
        needs = []
        for hour in range(hours):
            measured = _measured_hour(
                rows, stamp + hour * HOUR, now, exclude_flexible, exclude_cars
            )
            if measured is None:
                break
            net += measured
            if hour + 1 >= duration:
                needs.append(required_energy(net, spec, limits.reserve_soc))
        if needs and days <= LOOKBACK_DAYS:
            samples.append(needs[0])
            if days == 1:
                yesterday = needs
        if (
            rates
            and len(needs) == hours - duration + 1
            and (previous + timedelta(hours=hours)).timestamp() == stamp + hours * HOUR
        ):
            nights.append(Night(days, tuple(needs)))
    n = len(samples)
    if n < MIN_DAYS:
        return None
    rank = min(n, ceil((n + 1) * percentile))
    risk = sorted(samples)[rank - 1]
    ahead = [(s.load - s.pv, s.hours) for s in slots[edge:end]]
    if opened:  # only the part of the slot after the price went up
        dear = (slots[edge + 1].start.timestamp() - start.timestamp()) / HOUR
        ahead[0] = (ahead[0][0] * dear / ahead[0][1], dear)
    if closed:  # and the part of the last slot before it went down
        dear = (finish.timestamp() - slots[end - 1].start.timestamp()) / HOUR
        ahead[-1] = (ahead[-1][0] * dear / ahead[-1][1], dear)
    forecast = required_energy(ahead, spec, limits.reserve_soc)
    floor = max(spec.min_soc, limits.reserve_soc)
    base = max(risk, forecast)
    if floor >= spec.max_soc or base <= 0:
        return None
    evidence = Evidence()
    if until:
        evidence = learn_extension(
            nights,
            rates,
            until,
            base,
            percentile,
            cheap,
            spec.one_way,
            limits.wear,
            LOOKBACK_DAYS,
            MIN_DAYS,
        )
        # Past hungry nights alone cannot justify a purchase on a mild day.
        # The current forecast must also need the additional stored energy.
        remaining = [s for s in slots[edge:] if s.start.timestamp() < until.timestamp()]
        if all(isfinite(v) and v >= 0 for s in remaining for v in (s.pv, s.load)):
            outlook = required_energy(
                [(s.load - s.pv, s.hours) for s in remaining], spec, limits.reserve_soc
            )
            evidence = replace(
                evidence, extra_kwh=min(evidence.extra_kwh, max(0.0, outlook - base))
            )
        else:
            evidence = Evidence()
    # A short run of heavy evenings can outpace the two-week quantile.
    # Stress-test one repeat against one day with no use for extra energy.
    # Never count the same energy as both an overnight and a repeat allowance.
    normal = base + evidence.extra_kwh
    repeat = 0.0
    if (
        yesterday
        and yesterday[0] >= risk
        and yesterday[0] > max(median(samples), forecast)
        and rates
    ):
        for hour, (rate, need) in enumerate(zip(rates, yesterday, strict=False)):
            # Only use yesterday's *completed* local evening. A later, less
            # valuable hour cannot justify carrying more at this price.
            if hour and (finish + timedelta(hours=hour - 1)).date() != start.date():
                break
            if (rate - limits.wear) * spec.round_trip <= 2 * cheap:
                break
            repeat = need
    recent = max(0.0, repeat - normal)
    target = min(spec.max_soc, floor + 100 * (normal + recent) / spec.capacity)
    return PeakTarget(edge - 1, target, percentile, n, risk, forecast, evidence, recent)
