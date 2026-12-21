# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The planner: when to charge, hold, use or sell the battery, and when to run things.

Time is cut into half-hour slots. For the battery, every slot and every state of
charge is priced backwards from the end of the horizon (dynamic programming), so the
choice made now already accounts for tonight's peak and tomorrow's sun.

The prices are certain enough. The weather and the house are not, so the future is
priced on a deliberately worse day than forecast: less sun, more load. How much
worse comes from the learned forecast error and from what a mistake costs.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import pairwise
from statistics import NormalDist

from .battery import BatterySpec
from .ewma import clamp

SELF_USE = "self_use"
HOLD = "hold"
CHARGE = "charge"
EXPORT = "export"

LEVELS = 40
CHARGE_STEPS = (1 / 3, 2 / 3, 1.0)
# Buying needs to beat doing nothing by this much per kWh, so it never flutters.
HURDLE = 0.01
HOLD_WORTH = 0.005
# Grid charging should finish with slots to spare before the price goes up.
LATE_COST = 0.02
# Among equal prices it buys later, because the sun may still do the job for free,
# and in fewer, fuller slots.
EARLY_COST = 0.0003
SLOT_COST = 0.0005
GOAL_COST = 2.0  # per kWh short of a level the owner asked for by a set time


@dataclass(frozen=True)
class Slot:
    """What is expected in one slot. Energy in kWh, prices per kWh."""

    start: datetime
    hours: float
    pv: float
    load: float
    buy: float
    sell: float
    t_out: float | None = None
    sun: float = 0.0
    goal_soc: float = 0.0  # be at least this full when the slot ends; 0 is no goal
    peak_kw: float = 0.0  # grid use above this adds to a demand charge; 0 is none
    may_charge: bool | None = None  # buy for the battery here; None follows Limits


@dataclass(frozen=True)
class PlanSlot:
    """What the plan does in one slot, on the expected forecast."""

    start: datetime
    hours: float
    action: str
    charge_kw: float
    soc: float
    pv: float
    load: float
    flex: float
    grid_in: float
    grid_out: float
    buy: float
    sell: float
    lost: float = 0.0  # sun the export limit throws away, kWh


@dataclass(frozen=True)
class Limits:
    """What the site is allowed to do."""

    import_kw: float = 100.0
    export_kw: float = 100.0
    allow_grid_charge: bool = True
    allow_export: bool = False
    allow_hold: bool = True
    wear: float = 0.0  # cost per discharged kWh
    reserve_soc: float = 10.0
    storm_soc: float = 0.0  # hold at least this much, buying if needed
    peak_cost: float = 0.0  # what one more kW on the month's highest half hour costs


@dataclass
class Plan:
    """The whole plan plus what to do right now."""

    slots: list[PlanSlot] = field(default_factory=list)
    cost: float = 0.0
    action: str = SELF_USE
    charge_kw: float = 0.0
    target_soc: float | None = None
    reason: str = "No plan yet"
    stored_value: float | None = None  # what one more stored kWh is worth to the plan
    peak_over: float = 0.0  # kW the plan adds to the month's highest half hour

    discharged_kwh: float = 0.0
    wear_cost: float = 0.0

    @property
    def energy_cost(self) -> float:
        """Energy purchases less export credits. Total cost already includes wear."""
        return self.cost - self.wear_cost

    @property
    def lost(self) -> float:
        """KWh of sun the plan expects the export limit to throw away."""
        return sum(s.lost for s in self.slots)

    @property
    def lowest_soc(self) -> float | None:
        """The lowest charge the plan expects."""
        return min((s.soc for s in self.slots), default=None)

    def next_action(self) -> PlanSlot | None:
        """The next slot that does something other than the current action."""
        return next((s for s in self.slots if s.action != self.action), None)


def caution(under_cost: float, over_cost: float) -> float:
    """How many standard deviations of bad luck to plan for.

    This is the newsvendor rule. If running short costs 45c and a spare kWh wastes
    6c, plan for a day that only 12% of days are worse than.
    """
    if under_cost <= 0:
        return 0.0
    ratio = clamp(under_cost / (under_cost + max(over_cost, 0.001)), 0.5, 0.95)
    return NormalDist().inv_cdf(ratio)


def step(
    slot: Slot,
    flex: float,
    energy: float,
    action: str,
    fraction: float,
    spec: BatterySpec,
    limits: Limits,
) -> tuple[float, float, float, float, float]:
    """Physics of one slot.

    Returns (energy after, grid in, grid out, kWh charged, kWh discharged), with the
    battery's own losses taken off on the way in and again on the way out.
    """
    eff = spec.one_way
    top = spec.capacity * spec.max_soc / 100
    floor = spec.capacity * max(limits.reserve_soc, spec.min_soc) / 100
    room = spec.max_charge * slot.hours
    if spec.taper:  # the battery takes less as it fills, as measured
        room = spec.charge_room(energy, slot.hours)
    max_in = min(room, max(top - energy, 0.0) / eff)
    max_out = min(spec.max_discharge * slot.hours, max(energy - floor, 0.0) * eff)
    import_cap = limits.import_kw * slot.hours
    export_cap = limits.export_kw * slot.hours
    net = slot.pv - slot.load - flex
    charge = discharge = 0.0
    if action == CHARGE:
        wanted = min(max_in, room * fraction)
        from_sun = min(max(net, 0.0), max_in)
        charge = max(min(wanted, import_cap + net), from_sun)
    elif action == EXPORT:
        discharge = clamp(export_cap - net, 0.0, max_out)
    elif net > 0:
        charge = min(net, max_in)
    elif action == SELF_USE:
        discharge = min(-net, max_out)
    balance = net - charge + discharge
    return (
        energy + charge * eff - discharge / eff,
        max(-balance, 0.0),
        min(max(balance, 0.0), export_cap),
        charge,
        discharge,
    )


def _options(limits: Limits, slot: Slot | None = None) -> list[tuple[str, float]]:
    """The choices in one slot. A slot's own may_charge beats the plan-wide flag."""
    options = [(SELF_USE, 0.0)]
    if limits.allow_hold:
        options.append((HOLD, 0.0))
    charge = slot.may_charge if slot is not None else None
    if limits.allow_grid_charge if charge is None else charge:
        options += [(CHARGE, f) for f in CHARGE_STEPS]
    if limits.allow_export:
        options.append((EXPORT, 0.0))
    return options


def _interpolate(table: Sequence[float], energy: float, size: float) -> float:
    position = clamp(energy / size, 0.0, len(table) - 1)
    index = min(int(position), len(table) - 2)
    part = position - index
    return table[index] * (1 - part) + table[index + 1] * part


def _price_step(
    slot: Slot,
    flex: float,
    energy: float,
    option: tuple[str, float],
    spec: BatterySpec,
    limits: Limits,
    late: float,
) -> tuple[float, float, tuple[float, float, float, float, float]]:
    """(money spent, tie-breaking penalties, physics) for one choice."""
    action, fraction = option
    result = step(slot, flex, energy, action, fraction, spec, limits)
    after, grid_in, grid_out, charged, discharged = result
    money = grid_in * slot.buy - grid_out * slot.sell + discharged * limits.wear
    penalty = 0.0
    if action == CHARGE:
        surplus = max(slot.pv - slot.load - flex, 0.0)
        penalty += max(charged - surplus, 0.0) * (HURDLE + late) + SLOT_COST
    elif action == HOLD:
        penalty += 1e-4
    elif action == EXPORT:
        penalty += discharged * HURDLE
    if limits.storm_soc:
        short = spec.capacity * limits.storm_soc / 100 - after
        penalty += max(short, 0.0) * slot.hours * 2.0
    if slot.goal_soc:
        short = spec.capacity * min(slot.goal_soc, spec.max_soc) / 100 - after
        penalty += max(short, 0.0) * GOAL_COST
    if slot.peak_kw and limits.peak_cost and slot.hours:
        over = grid_in / slot.hours - slot.peak_kw
        penalty += max(over, 0.0) * limits.peak_cost
    return money, penalty, result


def _timing_costs(slots: Sequence[Slot]) -> list[float]:
    """Nudges per bought kWh: not too early, and never in the last cheap hour."""
    costs = []
    wait = 0  # slots until the price goes up
    for index in range(len(slots) - 1, -1, -1):
        buy = slots[index].buy
        rises = (
            index + 1 < len(slots)
            and slots[index + 1].buy > buy + abs(buy) * 0.15 + 0.005
        )
        wait = 0 if rises else wait + 1
        costs.append({0: LATE_COST, 1: LATE_COST / 2}.get(wait, EARLY_COST * wait))
    costs.reverse()
    return costs


def _future_costs(
    slots: Sequence[Slot],
    flex: Sequence[float],
    late: Sequence[float],
    spec: BatterySpec,
    limits: Limits,
    keep: float,
) -> list[list[float]]:
    """Cost-to-go after each slot, for every battery level."""
    size = spec.capacity / LEVELS
    # Energy left at the end is worth what it would cost to buy it back cheaply.
    table = [[-keep * size * level for level in range(LEVELS + 1)]]
    for index in range(len(slots) - 1, 0, -1):
        after = table[-1]
        options = _options(limits, slots[index])
        row = []
        for level in range(LEVELS + 1):
            best = float("inf")
            for option in options:
                money, penalty, result = _price_step(
                    slots[index],
                    flex[index],
                    level * size,
                    option,
                    spec,
                    limits,
                    late[index],
                )
                total = money + penalty + _interpolate(after, result[0], size)
                best = min(best, total)
            row.append(best)
        table.append(row)
    table.reverse()
    return table


def _average_costs(
    slots: Sequence[Slot],
    flex: Sequence[float],
    late: Sequence[float],
    spec: BatterySpec,
    limits: Limits,
    keep: float,
    scenarios: Sequence[tuple[float, float, float]],
    dearest: int,
    margin_kwh: float,
) -> list[list[float]]:
    """Cost-to-go averaged over several possible days, by their weights."""
    whole = sum(weight for weight, _, _ in scenarios) or 1.0
    average = [[0.0] * (LEVELS + 1) for _ in slots]
    for weight, sun, use in scenarios:
        day = [
            replace(
                s,
                pv=s.pv * max(sun, 0.0),
                load=s.load * max(use, 0.0) + (margin_kwh if i == dearest else 0.0),
            )
            for i, s in enumerate(slots)
        ]
        table = _future_costs(day, flex, late, spec, limits, keep)
        for row, costs in zip(average, table, strict=True):
            for level, cost in enumerate(costs):
                row[level] += cost * weight / whole
    return average


SPREAD = 3**0.5  # three points this far out match the spread of a bell curve
MOST_SPREAD = 0.35  # a forecast is never taken to be wrong by more than this


def three_days(
    sun_std: float, load_std: float, lean: float = 1.0
) -> list[tuple[float, float, float]]:
    """A poor day, the expected day and a good day, for plan_battery.

    sun_std and load_std are how far off the forecasts usually are, as fractions.
    lean is how much the poor day counts against the good one. At 1 they count
    the same. Above 1 the plan guards more against the poor day.
    """
    sun = clamp(sun_std, 0.0, MOST_SPREAD) * SPREAD
    use = clamp(load_std, 0.0, MOST_SPREAD) * SPREAD
    lean = clamp(lean, 0.25, 4.0)
    poor, good = lean / 6, 1 / (6 * lean)
    return [
        (poor, 1 - sun, 1 + use),
        (1 - poor - good, 1.0, 1.0),
        (good, 1 + sun, 1 - use),
    ]


def _peak_over(plan: Plan, slots: Sequence[Slot]) -> float:
    """How many kW the plan's highest window slot tops the month's highest so far."""
    over = 0.0
    for made, slot in zip(plan.slots, slots, strict=False):
        if slot.peak_kw and made.hours:
            over = max(over, made.grid_in / made.hours - slot.peak_kw)
    return over


def plan_battery(
    slots: Sequence[Slot],
    soc: float,
    spec: BatterySpec,
    limits: Limits,
    *,
    flex: Sequence[float] | None = None,
    sun_short: float = 0.0,
    load_extra: float = 0.0,
    margin_kwh: float = 0.0,
    previous: str | None = None,
    scenarios: Sequence[tuple[float, float, float]] = (),
) -> Plan:
    """Plan the battery over the slots, counting a demand charge once.

    A demand charge is paid on the single highest half hour of the month, but the
    table below can only charge for each slot by itself, which counts a new high
    once per slot and so avoids it too hard. So a few plans are made, each allowed
    a different new high for free, and the cheapest one wins with the new high
    paid for once.
    """

    def make(these: Sequence[Slot], rules: Limits) -> Plan:
        return _plan_once(
            these,
            soc,
            spec,
            rules,
            flex=flex,
            sun_short=sun_short,
            load_extra=load_extra,
            margin_kwh=margin_kwh,
            previous=previous,
            scenarios=scenarios,
        )

    plan = make(slots, limits)
    if not plan.slots or limits.peak_cost <= 0 or not any(s.peak_kw for s in slots):
        return plan
    keep = max(min(s.buy for s in slots) * spec.one_way, 0.0)

    def real_cost(made: Plan) -> float:
        left = spec.capacity * made.slots[-1].soc / 100
        return made.cost - keep * left + limits.peak_cost * made.peak_over

    plan.peak_over = _peak_over(plan, slots)
    blind = make(slots, replace(limits, peak_cost=0.0))
    most = _peak_over(blind, slots)
    best = plan
    for lift in sorted({round(x, 1) for x in (plan.peak_over, most / 2, most)}):
        if lift < 0.1:
            continue
        lifted = [
            replace(s, peak_kw=s.peak_kw + lift) if s.peak_kw else s for s in slots
        ]
        other = make(lifted, limits)
        other.peak_over = _peak_over(other, slots)
        if other.slots and real_cost(other) < real_cost(best) - 0.01:
            best = other
    return best


def _plan_once(
    slots: Sequence[Slot],
    soc: float,
    spec: BatterySpec,
    limits: Limits,
    *,
    flex: Sequence[float] | None = None,
    sun_short: float = 0.0,
    load_extra: float = 0.0,
    margin_kwh: float = 0.0,
    previous: str | None = None,
    scenarios: Sequence[tuple[float, float, float]] = (),
) -> Plan:
    """Plan the battery over the slots.

    sun_short and load_extra are fractions: 0.2 plans for 20% less sun or 20% more
    load. margin_kwh is extra energy to have in hand at the highest price.

    scenarios are (weight, sun factor, load factor) for several days that could
    happen. When given, each choice is judged by its average cost over all of them
    and the single worse day is not used.
    """
    if not slots or spec.capacity <= 0:
        return Plan()
    flexes = list(flex) if flex is not None else [0.0] * len(slots)
    late = _timing_costs(slots)
    dearest = max(range(len(slots)), key=lambda i: (slots[i].buy, -i))
    worse = [
        replace(
            s,
            pv=s.pv * max(1 - sun_short, 0.0),
            load=s.load * (1 + load_extra) + (margin_kwh if i == dearest else 0.0),
        )
        for i, s in enumerate(slots)
    ]
    keep = max(min(s.buy for s in slots) * spec.one_way, 0.0)
    if scenarios:
        future = _average_costs(
            slots, flexes, late, spec, limits, keep, scenarios, dearest, margin_kwh
        )
    else:
        future = _future_costs(worse, flexes, late, spec, limits, keep)
    size = spec.capacity / LEVELS
    # Staying put breaks near ties, but holding needs something worth saving for.
    best_later = max(s.buy for s in slots)
    if limits.allow_export:
        best_later = max(best_later, *(s.sell for s in slots))
    sticky = (
        previous != HOLD
        or limits.storm_soc > 0
        or any(s.goal_soc for s in slots)
        or best_later > slots[0].buy + HOLD_WORTH
    )
    plan = Plan()
    energy = spec.capacity * clamp(soc, 0.0, 100.0) / 100
    for index, slot in enumerate(slots):
        best_total = float("inf")
        best = None
        for option in _options(limits, slot):
            money, penalty, result = _price_step(
                slot, flexes[index], energy, option, spec, limits, late[index]
            )
            if option[0] == EXPORT and min(result[2], result[4]) < 0.01:
                continue  # nothing left to sell
            sun = max(slot.pv - slot.load - flexes[index], 0.0)
            if option[0] == CHARGE and result[3] - sun < 0.01:
                continue  # the sun does this by itself, and never buys in a cloud
            total = money + penalty + _interpolate(future[index], result[0], size)
            if index == 0 and sticky and option[0] == previous:
                total -= 0.005
            if best is None or total < best_total - 1e-9:
                best_total, best = total, (option[0], money, result)
        if best is None:  # there is always at least self-use
            break
        action, money, (energy, grid_in, grid_out, charged, discharged) = best
        plan.cost += money
        plan.discharged_kwh += discharged
        plan.wear_cost += discharged * limits.wear
        if index == 0:
            # The table also holds penalties; a stored kWh is never worth more
            # than the best price it could be used at.
            plan.stored_value = min(_stored_value(future[0], energy, size), best_later)
        sun_left = slot.pv - slot.load - flexes[index] - charged + discharged
        plan.slots.append(
            PlanSlot(
                start=slot.start,
                hours=slot.hours,
                action=action,
                charge_kw=round(charged / slot.hours, 2) if slot.hours else 0.0,
                soc=round(100 * energy / spec.capacity, 1),
                pv=slot.pv,
                load=slot.load,
                flex=flexes[index],
                grid_in=grid_in,
                grid_out=grid_out,
                buy=slot.buy,
                sell=slot.sell,
                lost=max(sun_left - grid_out, 0.0),
            )
        )
    first = plan.slots[0]
    plan.action = first.action
    plan.charge_kw = first.charge_kw if first.action == CHARGE else 0.0
    if first.action in (CHARGE, EXPORT):
        run = first
        for item in plan.slots:
            if item.action != first.action:
                break
            run = item
        plan.target_soc = run.soc
    plan.reason = explain(plan, limits, spec.min_soc)
    return plan


def _stored_value(table: Sequence[float], energy: float, size: float) -> float:
    """What one more kWh in the battery saves over the rest of the plan."""
    low = max(energy - size, 0.0)
    high = min(energy + size, size * (len(table) - 1))
    if high - low <= 0:
        return 0.0
    saved = _interpolate(table, low, size) - _interpolate(table, high, size)
    return max(saved / (high - low), 0.0)


def explain(plan: Plan, limits: Limits, min_soc: float = 0.0) -> str:
    """Describe the planned interval separately from the metered power flows."""
    first = plan.slots[0]
    dearest = max(plan.slots, key=lambda s: s.buy)
    if first.action == CHARGE:
        if limits.storm_soc and first.soc <= limits.storm_soc:
            return f"Filling to at least {limits.storm_soc:.0f}% for the storm reserve"
        if dearest.buy <= first.buy:
            return f"Buying at {first.buy:.3f} per kWh to charge to {plan.target_soc or 0:.0f}%"
        return (
            f"Buying at {first.buy:.3f} per kWh before the price rises to "
            f"{dearest.buy:.3f} at {dearest.start:%H:%M}, stopping at {plan.target_soc or 0:.0f}%"
        )
    if first.action == EXPORT:
        return (
            f"Selling at {first.sell:.3f} per kWh down to {plan.target_soc or 0:.0f}%"
        )
    if first.action == HOLD:
        if dearest.buy <= first.buy:
            return "Keeping the battery charge for later"
        return (
            f"Power is {first.buy:.3f} per kWh now, so the battery is saved for "
            f"{dearest.buy:.3f} at {dearest.start:%H:%M}"
        )
    demand = first.load + first.flex
    if first.charge_kw > 0:
        if demand == 0:
            return "The plan expects solar to fill the battery"
        return "The plan expects solar to supply the house and charge the battery"
    if first.grid_out > 0:
        return "The plan expects spare solar to go to the grid"
    if first.lost > 0:
        return "The plan expects the export limit to curtail spare solar"
    if demand == 0:
        return "The plan expects no household demand in this interval"
    if first.grid_in > 0:
        if demand - first.pv - first.grid_in > 1e-6:
            if first.pv > 0:
                return (
                    "The plan expects solar, battery and grid power to supply the house"
                )
            return "The plan expects the battery and grid to supply the house"
        if first.pv > 0:
            return "The plan expects solar and grid power to supply the house"
        if first.soc <= max(limits.reserve_soc, min_soc):
            return (
                "The plan expects the grid to supply the house at the battery reserve"
            )
        return "The plan expects the grid to supply the house"
    if first.pv >= demand:
        return "The plan expects solar to supply the house"
    if first.pv < demand * 0.05:
        return "The plan expects the battery to supply the house"
    return "The plan expects solar and battery power to supply the house"


@dataclass(frozen=True)
class Job:
    """Something that can wait for a better time."""

    key: str
    kw: float
    kwh: float
    earliest: datetime | None = None
    latest: datetime | None = None
    contiguous: bool = False
    solar_only: bool = False
    max_price: float | None = None


@dataclass(frozen=True)
class Booking:
    """Where a job landed."""

    key: str
    slots: dict[int, float]  # slot index: kWh
    cost: float
    short: float  # kWh that did not fit

    def starts(self, slots: Sequence[Slot]) -> datetime | None:
        """When the job first runs."""
        return slots[min(self.slots)].start if self.slots else None


def slot_cost(slot: Slot, spare: float, kwh: float, lost: float = 0.0) -> float:
    """Cost of kwh in a slot: spare sun first, at what it would have sold for.

    `lost` is the part of the spare sun the export limit would throw away. It is
    used first and costs nothing.
    """
    sun = min(spare, kwh)
    free = min(lost, sun)
    return (sun - free) * slot.sell + (kwh - sun) * slot.buy


def schedule(
    jobs: Sequence[Job],
    slots: Sequence[Slot],
    spare: Sequence[float],
    import_kw: float = 100.0,
    grid_in: Sequence[float] | None = None,
    lost: Sequence[float] | None = None,
) -> tuple[list[Booking], list[float]]:
    """Book jobs, in order, into the cheapest slots.

    spare is the kWh each slot would otherwise export, and lost is the part of it
    the export limit would throw away, which is free. Returns the bookings and the
    total kWh they add to each slot.
    """
    # Split at deadlines before sharing sun and grid headroom. Two jobs due
    # halfway through a slot must share only the first half's available energy.
    deadlines = {job.latest for job in jobs if job.latest is not None}
    parts: list[tuple[int, datetime, float]] = []
    left, free, used = [], [], []
    for original, slot in enumerate(slots):
        if slot.hours <= 0:
            continue
        end = slot.start + timedelta(hours=slot.hours)
        cuts = sorted(t for t in deadlines if slot.start < t < end)
        for start, until in pairwise([slot.start, *cuts, end]):
            hours = (until - start).total_seconds() / 3600
            share = hours / slot.hours
            parts.append((original, start, hours))
            left.append(spare[original] * share)
            free.append(lost[original] * share if lost is not None else 0.0)
            used.append(grid_in[original] * share if grid_in is not None else 0.0)
    total = [0.0] * len(slots)
    bookings = []
    for job in jobs:
        allowed = []
        for index, (original, start, hours) in enumerate(parts):
            slot = slots[original]
            if job.latest and start >= job.latest:
                continue
            if job.earliest and slot.start < job.earliest:
                continue
            headroom = max(import_kw * hours - used[index], 0.0) + left[index]
            kwh = min(job.kw * hours, headroom)
            if job.solar_only:
                kwh = min(kwh, left[index])
                if kwh < job.kw * hours * 0.5:
                    continue
            if kwh <= 0:
                continue
            price = slot_cost(slot, left[index], kwh, free[index]) / kwh
            if job.max_price is not None and price > job.max_price:
                continue
            allowed.append((price, index, kwh))
        booked: dict[int, float] = {}
        need = job.kwh
        if job.contiguous:
            booked = _best_run(allowed, need)
            need -= sum(booked.values())
        else:
            for _, index, kwh in sorted(allowed):
                if need <= 1e-6:
                    break
                booked[index] = min(kwh, need)
                need -= booked[index]
        cost = 0.0
        combined: dict[int, float] = {}
        for index, kwh in booked.items():
            original = parts[index][0]
            cost += slot_cost(slots[original], left[index], kwh, free[index])
            sun = min(left[index], kwh)
            left[index] -= sun
            free[index] = max(free[index] - sun, 0.0)
            used[index] += kwh - sun
            total[original] += kwh
            combined[original] = combined.get(original, 0.0) + kwh
        bookings.append(Booking(job.key, combined, cost, max(need, 0.0)))
    return bookings, total


def sun_to_battery(plan: Plan) -> list[float]:
    """KWh per slot that the plan puts into the home battery from the sun."""
    return [max(s.pv - s.load - s.flex - s.grid_out - s.lost, 0.0) for s in plan.slots]


def schedule_ranked(
    first: Sequence[Job],
    rest: Sequence[Job],
    slots: Sequence[Slot],
    plan: Plan,
    import_kw: float = 100.0,
    again: Callable[[list[float]], Plan] | None = None,
) -> tuple[list[Booking], list[float]]:
    """Book jobs when some of them come before the home battery.

    `first` may also use the sun the plan puts into the home battery. `rest` gets
    only the sun that is still sold after that. Sun taken from the battery in the
    morning leaves room in it for the afternoon, so less is sold then: `again`
    makes the plan once more with what `first` uses, and `rest` is booked on that.
    With nothing in `first` this is `schedule`.
    """
    sold = spare_energy(plan)
    wasted = [s.lost for s in plan.slots]
    bought = [s.grid_in for s in plan.slots]
    if not first:
        return schedule(rest, slots, sold, import_kw, bought, wasted)
    stored = sun_to_battery(plan)
    early, took = schedule(
        first,
        slots,
        [a + b for a, b in zip(sold, stored, strict=True)],
        import_kw,
        bought,
        wasted,
    )
    if not rest:
        return early, took
    if again is not None and any(took):
        after = again(took)
        left, used = spare_energy(after), [s.grid_in for s in after.slots]
        wasted = [s.lost for s in after.slots]
    else:
        left = [max(a - t, 0.0) for a, t in zip(sold, took, strict=True)]
        wasted = [max(w - t, 0.0) for w, t in zip(wasted, took, strict=True)]
        used = [
            g + max(t - a - b, 0.0)
            for g, t, a, b in zip(bought, took, sold, stored, strict=True)
        ]
    late, more = schedule(rest, slots, left, import_kw, used, wasted)
    return [*early, *late], [a + b for a, b in zip(took, more, strict=True)]


def _best_run(
    allowed: Sequence[tuple[float, int, float]], need: float
) -> dict[int, float]:
    """Cheapest unbroken run that delivers the energy."""
    by_index = {index: (price, kwh) for price, index, kwh in allowed}
    best: dict[int, float] = {}
    best_cost = float("inf")
    for start in sorted(by_index):
        run: dict[int, float] = {}
        left, cost, index = need, 0.0, start
        while left > 1e-6 and index in by_index:
            price, kwh = by_index[index]
            run[index] = min(kwh, left)
            cost += run[index] * price
            left -= run[index]
            index += 1
        if left <= 1e-6 and cost < best_cost - 1e-9:
            best, best_cost = run, cost
    return best


def runs_low_at(plan: Plan, floor_soc: float) -> datetime | None:
    """When the plan first leaves the battery at its reserve with dearer power to buy.

    A time of use plan often empties the battery on purpose while power is at its
    cheapest, and buys that cheap power for the house. That is the plan working,
    not the battery running low, so it is not counted. On one price all day,
    reaching the reserve always counts.
    """
    if not plan.slots:
        return None
    cheapest = min(s.buy for s in plan.slots)
    # Cheap means not dear by the same rule the review of yesterday uses.
    cheap = cheapest + abs(cheapest) * 0.15 + 0.005
    varies = any(s.buy > cheap for s in plan.slots)
    return next(
        (
            s.start
            for s in plan.slots
            if s.soc <= floor_soc and not (varies and s.buy <= cheap)
        ),
        None,
    )


def spare_energy(plan: Plan) -> list[float]:
    """KWh per slot of sun the house and battery do not take.

    That is what the plan would send to the grid, plus what the export limit
    would throw away.
    """
    return [(0.0 if s.action == EXPORT else s.grid_out) + s.lost for s in plan.slots]
