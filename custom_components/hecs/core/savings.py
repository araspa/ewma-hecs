"""Money: what it cost, what it would have cost, and which plan is cheapest."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .battery import BatterySpec
from .ledger import HourRow
from .planner import SELF_USE, Limits, Slot, plan_battery, step
from .tariff import Tariff

Clock = Callable[[int], datetime]  # UTC timestamp to local time


def hour_rates(tariff: Tariff, when: datetime) -> tuple[float, float]:
    """Average buy and sell price over the hour, sampled each quarter."""
    points = [when + timedelta(minutes=m) for m in (0, 15, 30, 45)]
    return (
        sum(tariff.import_rate(p) for p in points) / 4,
        sum(tariff.export_price(p) for p in points) / 4,
    )


def row_rates(row: HourRow, tariff: Tariff, clock: Clock) -> tuple[float, float]:
    """The recorded prices of a live hour or an event, else what the plan says."""
    if row.price_in is not None and row.price_out is not None:
        return row.price_in, row.price_out
    return hour_rates(tariff, clock(row.ts))


@dataclass(frozen=True)
class Bill:
    """Cost of a period. Positive means you pay."""

    actual: float
    no_battery: float
    no_solar: float
    supply: float
    days: int

    @property
    def saved_battery(self) -> float:
        """What the battery saved."""
        return self.no_battery - self.actual

    @property
    def saved_total(self) -> float:
        """What solar and battery saved together."""
        return self.no_solar - self.actual


def bill(rows: Sequence[HourRow], tariff: Tariff, clock: Clock) -> Bill:
    """Compare the real cost with the same house without its battery or solar."""
    actual = no_battery = no_solar = 0.0
    days = set()
    for row in rows:
        days.add(clock(row.ts).date())
        buy, sell = row_rates(row, tariff, clock)
        actual += row.cost - row.credit
        net = row.load - row.pv
        no_battery += max(net, 0.0) * buy - max(-net, 0.0) * sell
        no_solar += row.load * buy
    supply = tariff.supply_per_day * len(days)
    return Bill(
        actual + supply, no_battery + supply, no_solar + supply, supply, len(days)
    )


def cost_gap(rows: Sequence[HourRow], tariff: Tariff, clock: Clock) -> float:
    """What was paid above the cheapest price on offer that day.

    Zero means every bought kWh was bought at the day's lowest rate.
    """
    by_day: dict[date, list[HourRow]] = {}
    for row in rows:
        by_day.setdefault(clock(row.ts).date(), []).append(row)
    gap = 0.0
    for day_rows in by_day.values():
        midnight = clock(day_rows[0].ts).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        known = [r.price_in for r in day_rows if r.price_in is not None]
        if not (tariff.live and known):  # live prices are only in the history
            known += [
                tariff.import_rate(midnight + timedelta(minutes=30 * i))
                for i in range(48)
            ]
        cheapest = min(known)
        paid = sum(r.cost for r in day_rows)
        gap += paid - cheapest * sum(r.grid_in for r in day_rows)
    return max(gap, 0.0)


def compare_plans(
    rows: Sequence[HourRow],
    plans: Sequence[Tariff],
    clock: Clock,
    own: Tariff | None = None,
) -> list[tuple[str, float | None]]:
    """Cost of the same measured grid use on each plan, cheapest first.

    Habits and battery timing are kept as they were, so this slightly undersells a
    plan the battery would be run differently for.

    A plan with live prices can only be priced when it is the house's `own` plan,
    from the prices that were recorded. For any other the cost is None.
    """
    results: list[tuple[str, float | None]] = []
    for tariff in plans:
        if tariff.live and (
            tariff is not own or not rows or any(r.price_in is None for r in rows)
        ):
            results.append((tariff.name, None))
            continue
        total = 0.0
        days = set()
        for row in rows:
            when = clock(row.ts)
            days.add(when.date())
            if tariff.live:
                total += row.cost - row.credit
                continue
            buy, sell = hour_rates(tariff, when)
            total += row.grid_in * buy - row.grid_out * sell
        results.append((tariff.name, total + tariff.supply_per_day * len(days)))
    return sorted(results, key=lambda item: (item[1] is None, item[1] or 0.0))


def retimed_costs(
    rows: Sequence[HourRow],
    plans: Sequence[Tariff],
    spec: BatterySpec,
    limits: Limits,
    clock: Clock,
    own: Tariff | None = None,
) -> dict[str, float | None]:
    """Each plan's cost with the battery run for that plan, at best.

    The same sun and the same house use, with the battery planned in hindsight for
    the plan's own prices. A plan that times the battery differently gets its due
    here; a real year lands between this and the cost as the battery was run. As
    in `compare_plans`, a plan with live prices is only priced when it is `own`.
    """
    days = len({clock(r.ts).date() for r in rows})
    found: dict[str, float | None] = {}
    for tariff in plans:
        if not rows or (
            tariff.live and (tariff is not own or any(r.price_in is None for r in rows))
        ):
            found[tariff.name] = None
            continue
        _, best = what_if(rows, tariff, spec, limits, clock)
        found[tariff.name] = best + tariff.supply_per_day * days
    return found


def what_if(
    rows: Sequence[HourRow],
    tariff: Tariff,
    spec: BatterySpec,
    limits: Limits,
    clock: Clock,
    *,
    solar_scale: float = 1.0,
) -> tuple[float, float]:
    """Replay history with a different battery or more solar.

    Returns (cost of simple self-use, cost with perfect foresight). The real result
    lands between the two, which is why both are reported.
    """
    slots = []
    for row in rows:
        when = clock(row.ts)
        rates = row_rates(row, tariff, clock) if tariff.live else None
        buy, sell = rates or hour_rates(tariff, when)
        slots.append(Slot(when, 1.0, row.pv * solar_scale, row.load, buy, sell))
    if not slots:
        return 0.0, 0.0
    floor = spec.capacity * max(limits.reserve_soc, spec.min_soc) / 100
    # Energy still in the battery at the end is credited at the cheapest price.
    refund = spec.one_way * min(s.buy for s in slots)
    simple, energy = 0.0, floor
    for slot in slots:
        energy, grid_in, grid_out, _, _ = step(
            slot, 0.0, energy, SELF_USE, 0.0, spec, limits
        )
        simple += grid_in * slot.buy - grid_out * slot.sell
    simple -= (energy - floor) * refund
    if spec.capacity <= 0:
        return simple, simple
    smart, soc = 0.0, 100 * floor / spec.capacity
    for index in range(0, len(slots), 24):
        plan = plan_battery(slots[index : index + 36], soc, spec, limits)
        day = plan.slots[:24]
        smart += sum(s.grid_in * s.buy - s.grid_out * s.sell for s in day)
        soc = day[-1].soc
    smart -= (soc / 100 * spec.capacity - floor) * refund
    return simple, min(smart, simple)
