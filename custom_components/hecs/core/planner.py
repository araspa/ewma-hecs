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
from datetime import datetime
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


@dataclass
class Plan:
    """The whole plan plus what to do right now."""

    slots: list[PlanSlot] = field(default_factory=list)
    cost: float = 0.0
    action: str = SELF_USE
    charge_kw: float = 0.0
    target_soc: float | None = None
    reason: str = "No plan yet"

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
    max_in = min(spec.max_charge * slot.hours, max(top - energy, 0.0) / eff)
    max_out = min(spec.max_discharge * slot.hours, max(energy - floor, 0.0) * eff)
    import_cap = limits.import_kw * slot.hours
    export_cap = limits.export_kw * slot.hours
    net = slot.pv - slot.load - flex
    charge = discharge = 0.0
    if action == CHARGE:
        wanted = min(max_in, spec.max_charge * slot.hours * fraction)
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


def _options(limits: Limits) -> list[tuple[str, float]]:
    options = [(SELF_USE, 0.0)]
    if limits.allow_hold:
        options.append((HOLD, 0.0))
    if limits.allow_grid_charge:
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
    return money, penalty, result


def _timing_costs(slots: Sequence[Slot]) -> list[float]:
    """Nudges per bought kWh: not too early, and never in the last cheap hour."""
    costs = []
    wait = 0  # slots until the price goes up
    for index in range(len(slots) - 1, -1, -1):
        buy = slots[index].buy
        rises = index + 1 < len(slots) and slots[index + 1].buy > buy * 1.15 + 0.005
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
    options = _options(limits)
    size = spec.capacity / LEVELS
    # Energy left at the end is worth what it would cost to buy it back cheaply.
    table = [[-keep * size * level for level in range(LEVELS + 1)]]
    for index in range(len(slots) - 1, 0, -1):
        after = table[-1]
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
        or best_later > slots[0].buy + HOLD_WORTH
    )
    plan = Plan()
    energy = spec.capacity * clamp(soc, 0.0, 100.0) / 100
    for index, slot in enumerate(slots):
        best_total = float("inf")
        best = None
        for option in _options(limits):
            money, penalty, result = _price_step(
                slot, flexes[index], energy, option, spec, limits, late[index]
            )
            if option[0] == EXPORT and result[4] < 0.01:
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
        action, money, (energy, grid_in, grid_out, charged, _) = best
        plan.cost += money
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
    plan.reason = explain(plan, limits)
    return plan


def explain(plan: Plan, limits: Limits) -> str:
    """One plain sentence for what the battery is doing now."""
    first = plan.slots[0]
    dearest = max(plan.slots, key=lambda s: s.buy)
    if first.action == CHARGE:
        if limits.storm_soc and first.soc <= limits.storm_soc:
            return f"Filling to at least {limits.storm_soc:.0f}% for the storm reserve"
        return (
            f"Buying at {first.buy:.3f} now to avoid {dearest.buy:.3f} "
            f"at {dearest.start:%H:%M}; stopping at {plan.target_soc or 0:.0f}%"
        )
    if first.action == EXPORT:
        return f"Selling at {first.sell:.3f}; the house is still covered afterwards"
    if first.action == HOLD:
        return (
            f"Power is {first.buy:.3f} now, so the battery is saved for "
            f"{dearest.buy:.3f} at {dearest.start:%H:%M}"
        )
    if first.pv > first.load + first.flex:
        return "Solar is running the house and filling the battery"
    if first.load > 0 and first.grid_in > first.load * 0.5:
        return "The battery is at its reserve, so the grid is running the house"
    if first.pv < first.load * 0.05:
        return "The battery is running the house"
    return "Solar and battery are running the house"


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


def slot_cost(slot: Slot, spare: float, kwh: float) -> float:
    """Cost of kwh in a slot: spare sun first, at what it would have sold for."""
    sun = min(spare, kwh)
    return sun * slot.sell + (kwh - sun) * slot.buy


def schedule(
    jobs: Sequence[Job],
    slots: Sequence[Slot],
    spare: Sequence[float],
    import_kw: float = 100.0,
    grid_in: Sequence[float] | None = None,
) -> tuple[list[Booking], list[float]]:
    """Book jobs, in order, into the cheapest slots.

    spare is the kWh each slot would otherwise export. Returns the bookings and the
    total kWh they add to each slot.
    """
    left = list(spare)
    used = list(grid_in) if grid_in is not None else [0.0] * len(slots)
    total = [0.0] * len(slots)
    bookings = []
    for job in jobs:
        allowed = []
        for index, slot in enumerate(slots):
            if job.latest and slot.start >= job.latest:
                continue
            if job.earliest and slot.start < job.earliest:
                continue
            # A slot that ends after the deadline only counts up to the deadline.
            hours = slot.hours
            if job.latest:
                hours = min(hours, (job.latest - slot.start).total_seconds() / 3600)
            headroom = max(import_kw * slot.hours - used[index], 0.0) + left[index]
            kwh = min(job.kw * hours, headroom)
            if job.solar_only:
                kwh = min(kwh, left[index])
                if kwh < job.kw * hours * 0.5:
                    continue
            if kwh <= 0:
                continue
            price = slot_cost(slot, left[index], kwh) / kwh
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
        for index, kwh in booked.items():
            cost += slot_cost(slots[index], left[index], kwh)
            sun = min(left[index], kwh)
            left[index] -= sun
            used[index] += kwh - sun
            total[index] += kwh
        bookings.append(Booking(job.key, booked, cost, max(need, 0.0)))
    return bookings, total


def sun_to_battery(plan: Plan) -> list[float]:
    """KWh per slot that the plan puts into the home battery from the sun."""
    return [max(s.pv - s.load - s.flex - s.grid_out, 0.0) for s in plan.slots]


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
    bought = [s.grid_in for s in plan.slots]
    if not first:
        return schedule(rest, slots, sold, import_kw, bought)
    stored = sun_to_battery(plan)
    early, took = schedule(
        first,
        slots,
        [a + b for a, b in zip(sold, stored, strict=True)],
        import_kw,
        bought,
    )
    if not rest:
        return early, took
    if again is not None and any(took):
        after = again(took)
        left, used = spare_energy(after), [s.grid_in for s in after.slots]
    else:
        left = [max(a - t, 0.0) for a, t in zip(sold, took, strict=True)]
        used = [
            g + max(t - a - b, 0.0)
            for g, t, a, b in zip(bought, took, sold, stored, strict=True)
        ]
    late, more = schedule(rest, slots, left, import_kw, used)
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
    """KWh per slot that the plan would send to the grid from the sun."""
    return [0.0 if s.action == EXPORT else s.grid_out for s in plan.slots]
