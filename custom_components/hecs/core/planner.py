# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The planner: when to charge, hold, use or sell the battery, and when to run things.

Time is cut into half-hour slots. For the battery, every slot and every state of
charge is priced backwards from the end of the horizon (dynamic programming), so the
choice made now already accounts for tonight's peak and tomorrow's sun.

The prices are certain enough. The weather and the house are not, so every choice is
priced on three days at once: a poor one (less sun, more load), the expected one and a
good one. The learned forecast error sets how far apart they are. Their costs are
averaged before a move is chosen, because the battery cannot know which day it will be.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import pairwise
from math import ceil, isfinite
from statistics import NormalDist

from .allowance import Tier, Used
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
# Each kWh over the import limit. Saving charge for such an hour is weighed like a goal.
# Not using the charge that is there is never worth it, whatever the price.
OVER_COST = 2.0
REFUSED = 1000.0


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
    economic_goal_soc: float = 0.0  # peak protection only; never an owner's goal
    charge_to: float = 100.0  # bought power fills the battery no higher than this
    peak_cost: float | None = None  # one more kW in this month; None follows Limits
    stopped: bool = False  # HECS stops selling here, as it costs money
    tier: Tier | None = None  # a daily limit on the price of this slot
    quota: float | None = None  # kWh of that limit a planning pass gives this slot

    @property
    def earns(self) -> float:
        """What a kWh to the grid counts for. Nothing is sold while selling is stopped."""
        return 0.0 if self.stopped else self.sell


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
    lost: float = 0.0  # sun the export limit, or a stop of the selling, holds back, kWh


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
        """KWh of sun the plan expects to lose to the export limit or a stop."""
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
    # While HECS stops the selling, spare sun is not made and nothing goes out.
    export_cap = 0.0 if slot.stopped else limits.export_kw * slot.hours
    net = slot.pv - slot.load - flex
    charge = discharge = 0.0
    if action == CHARGE:
        ceiling = spec.capacity * slot.charge_to / 100
        wanted = min(max_in, room * fraction, max(ceiling - energy, 0.0) / eff)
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
    if limits.allow_export and not (slot is not None and slot.stopped):
        options.append((EXPORT, 0.0))
    return options


def _choices(
    limits: Limits, slot: Slot, flex: float, spec: BatterySpec
) -> list[tuple[str, float]]:
    """The choices in a slot, with one more that buys exactly its quota."""
    options = _options(limits, slot)
    if not slot.quota or slot.tier is None or slot.tier.share <= 0:
        return options
    room = spec.max_charge * slot.hours
    wanted = slot.quota / slot.tier.share + slot.pv - slot.load - flex
    if room > 0 and 0 < wanted < room and any(o[0] == CHARGE for o in options):
        options.append((CHARGE, wanted / room))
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
    money = grid_in * slot.buy - grid_out * slot.earns + discharged * limits.wear
    if slot.quota is not None and slot.tier is not None:
        money += slot.tier.extra * max(grid_in * slot.tier.share - slot.quota, 0.0)
    penalty = 0.0
    if action == CHARGE:
        surplus = max(slot.pv - slot.load - flex, 0.0)
        penalty += max(charged - surplus, 0.0) * (HURDLE + late) + SLOT_COST
    elif action == HOLD:
        penalty += 1e-4
    elif action == EXPORT:
        penalty += discharged * HURDLE
    over = grid_in - limits.import_kw * slot.hours
    if over > 1e-9:
        kept = spec.capacity * limits.storm_soc / 100  # the storm reserve comes first
        idle = action in (HOLD, CHARGE) and energy > kept + 1e-9
        penalty += over * (REFUSED if idle else OVER_COST)
    if limits.storm_soc:
        short = spec.capacity * limits.storm_soc / 100 - after
        penalty += max(short, 0.0) * slot.hours * 2.0
    goal = slot.goal_soc or slot.economic_goal_soc
    if goal:
        short = spec.capacity * min(goal, spec.max_soc) / 100 - after
        penalty += max(short, 0.0) * GOAL_COST
    if slot.peak_kw and limits.peak_cost and slot.hours:
        over = grid_in / slot.hours - slot.peak_kw
        penalty += max(over, 0.0) * _peak_cost(slot, limits)
    return money, penalty, result


def _peak_cost(slot: Slot, limits: Limits) -> float:
    """What one more kW costs in the month of this slot. Months differ in days."""
    return limits.peak_cost if slot.peak_cost is None else slot.peak_cost


def _timing_costs(slots: Sequence[Slot]) -> list[float]:
    """Nudges per bought kWh: not too early, and never in the last cheap hour."""
    costs = []
    # The first slot is often short. When others are too, the plan follows a price
    # that changes within the half hour, and time is counted instead of slots. A
    # short dip is then not passed over for ending in a dearer five minutes.
    short = any(0 < s.hours < 0.4 for s in slots[1:])
    wait = 0.0  # slots, or half hours, until the price goes up
    for index in range(len(slots) - 1, -1, -1):
        buy = slots[index].buy
        rises = (
            index + 1 < len(slots)
            and slots[index + 1].buy > buy + abs(buy) * 0.15 + 0.005
        )
        size = min(slots[index].hours / 0.5, 1.0) if short else 1.0
        wait = 0.0 if rises else wait + size
        spare = {True: LATE_COST * size, False: LATE_COST / 2 * size}
        costs.append(spare[wait == 0] if wait <= 1 else EARLY_COST * wait)
    costs.reverse()
    return costs


def _only_for_goals(
    slots: Sequence[Slot],
    flex: Sequence[float],
    late: Sequence[float],
    spec: BatterySpec,
    limits: Limits,
    sun: float,
    use: float,
) -> tuple[Sequence[Slot], Sequence[float]]:
    """Keep what a goal may buy to what that goal needs.

    With grid charging off, a goal is the only reason to buy. So no slot buys above
    the goal less the sun still to come, worked out for a poor day. Buying here to
    use it at a dear hour and fill up again before the goal is trading, so what that
    would earn is added to the nudge against buying here. As before a price rise, the
    last slots are left to spare.
    """
    if limits.allow_grid_charge or not any(s.may_charge for s in slots):
        return slots, late
    kept, nudges = list(slots), list(late)
    need = earn = 0.0
    wait = 0  # slots until the goal
    refill = float("inf")  # the lowest price between here and the goal
    for index in range(len(slots) - 1, -1, -1):
        slot = slots[index]
        goal = spec.capacity * min(slot.goal_soc, spec.max_soc) / 100
        if goal and goal >= need:
            need, earn, wait, refill = goal, 0.0, 0, float("inf")
        if slot.may_charge:
            kept[index] = replace(slot, charge_to=100 * need / spec.capacity)
            spare = {0: LATE_COST, 1: LATE_COST / 2}.get(wait, 0.0)
            # The goal itself comes first, so the nudge stays below its cost.
            nudges[index] = max(late[index], spare) + min(earn, GOAL_COST / 2)
        wait += 1
        net = slot.pv * sun - slot.load * use - flex[index]
        if net > 0:  # a battery that slows down as it fills takes less of the sun
            slowed = spec.charge_start(need, slot.hours)
            need = max(need - net * spec.one_way, slowed)
        elif need and not limits.allow_hold:  # the house will take this out again
            moved = min(-net, spec.max_discharge * slot.hours)
            need = min(need + moved / spec.one_way, spec.capacity * spec.max_soc / 100)
        worth = slot.buy if net < 0 else 0.0
        if limits.allow_export:
            worth = max(worth, slot.earns)
        earn = max(earn, worth * spec.one_way**2 - refill)
        refill = min(refill, slot.buy)
    return kept, nudges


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
    # Value closing inventory by cheap imports it can displace after discharge.
    table = [[-keep * size * level for level in range(LEVELS + 1)]]
    for index in range(len(slots) - 1, 0, -1):
        after = table[-1]
        options = _choices(limits, slots[index], flex[index], spec)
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
                if option[0] == CHARGE and not limits.allow_hold:
                    slot = slots[index]
                    sun = max(slot.pv - slot.load - flex[index], 0.0)
                    if result[3] - sun < 0.01:
                        continue  # buying nothing is no way to hold the charge
                total = money + penalty + _interpolate(after, result[0], size)
                best = min(best, total)
            row.append(best)
        table.append(row)
    table.reverse()
    return table


# First interval and its own cost-to-go for a single weather scenario.
_FirstCase = tuple[float, Slot, list[float]]


def _needs_protection(
    slots: Sequence[Slot],
    flex: Sequence[float],
    energy: float,
    spec: BatterySpec,
    limits: Limits,
    scenarios: Sequence[tuple[float, float, float]],
) -> bool:
    """Keep ordinary planning when the forecast already covers the peak goal."""
    if (
        not scenarios
        or not any(s.economic_goal_soc for s in slots)
        or not limits.allow_grid_charge
        or limits.allow_export
        or limits.storm_soc
        or limits.peak_cost
        or any(s.goal_soc for s in slots)
        or not all(isfinite(v) and v >= 0 for case in scenarios for v in case)
        or not any(weight for weight, _, _ in scenarios)
    ):
        return False
    for index, (slot, extra) in enumerate(zip(slots, flex, strict=True)):
        before = energy
        energy = step(slot, extra, energy, SELF_USE, 0.0, spec, limits)[0]
        if slot.economic_goal_soc:
            goal = spec.capacity * min(slot.economic_goal_soc, spec.max_soc) / 100
            if energy + 0.01 < goal:
                return True
            # In the last cheap interval a forecast refill has no recovery
            # time. Price the same executable request under poorer weather.
            if index or before >= goal:
                return False
            return any(
                weight > 0
                and step(
                    replace(slot, pv=slot.pv * sun, load=slot.load * use),
                    extra,
                    before,
                    SELF_USE,
                    0.0,
                    spec,
                    limits,
                )[0]
                + 0.01
                < goal
                for weight, sun, use in scenarios
            )
    return False


def _top_up_option(
    slot: Slot, energy: float, spec: BatterySpec, limits: Limits
) -> tuple[str, float] | None:
    """Price a small final top-up alongside the coarse charger presets.

    Use the same rate resolution as the command. The step simulation still
    clips the request to load, generation, headroom, taper and capacity.
    """
    if (
        not limits.allow_grid_charge
        or slot.may_charge is False
        or slot.goal_soc
        or limits.storm_soc
        or limits.peak_cost
        or limits.allow_export
        or not 0 < slot.economic_goal_soc <= spec.max_soc
        or slot.hours <= 0
    ):
        return None
    gap = spec.capacity * slot.economic_goal_soc / 100 - energy
    room = spec.charge_room(energy, slot.hours)
    if gap <= 0 or room <= 0:
        return None
    kw = max(0.2, ceil(100 * gap / spec.one_way / slot.hours - 1e-9) / 100)
    fraction = kw * slot.hours / room
    return (CHARGE, fraction) if 0 < fraction < 1 else None


def _first_cost(
    cases: Sequence[_FirstCase],
    option: tuple[str, float],
    energy: float,
    charged: float,
    flex: float,
    spec: BatterySpec,
    limits: Limits,
    late: float,
) -> float:
    """Score one executable request before finding out which forecast was right."""
    mode, fraction = option
    if mode == CHARGE:
        # The nominal plan may have clipped the requested power to available
        # headroom. Each scenario gets that same rounded kW request.
        hours = cases[0][1].hours
        room = spec.charge_room(energy, hours)
        fraction = min(1.0, round(charged / hours, 2) * hours / room) if room else 0.0
    total = 0.0
    for weight, first, continuation in cases:
        cost, penalty, result = _price_step(
            first, flex, energy, (mode, fraction), spec, limits, late
        )
        future = _interpolate(continuation, result[0], spec.capacity / LEVELS)
        total += weight * (cost + penalty + future)
    return total


def _forecast_with_margin(
    slots: Sequence[Slot],
    flex: Sequence[float],
    spec: BatterySpec,
    sun: float,
    use: float,
    margin_kwh: float,
) -> list[Slot]:
    """Price the learned allowance once, where the battery can actually deliver it.

    Putting all the extra demand into one busy interval can make it impossible
    to cover even with a full battery. Share it across the first peak block in
    proportion to remaining discharge capacity, including already booked loads.
    Do this separately for each weather case. The meter forecast stays untouched.
    """
    day = [
        replace(s, pv=s.pv * max(sun, 0.0), load=s.load * max(use, 0.0)) for s in slots
    ]
    if not isfinite(margin_kwh) or margin_kwh <= 0 or not day:
        return day
    first = max(range(len(day)), key=lambda i: day[i].buy)
    # Only future costs can change today's purchase. The current interval
    # is priced from its own forecast, even if the peak has already started.
    room = {}
    for i in range(max(first, 1), len(day)):
        slot = day[i]
        if slot.buy != day[first].buy:
            break
        demand = max(slot.load + flex[i] - slot.pv, 0.0)
        spare = spec.max_discharge * slot.hours - demand
        if spare > 0:
            room[i] = spare
    available = sum(room.values())
    if available > 0:
        share = min(margin_kwh / available, 1.0)
        for i, spare in room.items():
            day[i] = replace(day[i], load=day[i].load + share * spare)
    return day


def _average_costs(
    slots: Sequence[Slot],
    flex: Sequence[float],
    late: Sequence[float],
    spec: BatterySpec,
    limits: Limits,
    keep: float,
    scenarios: Sequence[tuple[float, float, float]],
    margin_kwh: float,
    first_cases: list[_FirstCase] | None = None,
) -> list[list[float]]:
    """Average continuation costs, optionally keeping each first-step row."""
    whole = sum(weight for weight, _, _ in scenarios) or 1.0
    average = [[0.0] * (LEVELS + 1) for _ in slots]
    for weight, sun, use in scenarios:
        day = _forecast_with_margin(slots, flex, spec, sun, use, margin_kwh)
        table = _future_costs(day, flex, late, spec, limits, keep)
        if first_cases is not None:
            first_cases.append((weight / whole, day[0], table[0]))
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


def _peak_over(plan: Plan, slots: Sequence[Slot]) -> dict[int, float]:
    """How many kW the plan's highest window slot tops the highest so far, per month."""
    over: dict[int, float] = {}
    for made, slot in zip(plan.slots, slots, strict=False):
        if slot.peak_kw and made.hours:
            month = slot.start.month
            extra = made.grid_in / made.hours - slot.peak_kw
            over[month] = max(over.get(month, 0.0), extra)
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
    """Plan the battery over the slots, keeping to any daily limit on a price."""

    def make(these: Sequence[Slot]) -> Plan:
        return _plan_peaks(
            these,
            soc,
            spec,
            limits,
            flex=flex,
            sun_short=sun_short,
            load_extra=load_extra,
            margin_kwh=margin_kwh,
            previous=previous,
            scenarios=scenarios,
        )

    if not any(s.tier for s in slots) or spec.capacity <= 0:
        return make(slots)
    extra = list(flex) if flex is not None else [0.0] * len(slots)
    return _plan_limited(slots, extra, spec, limits, make)


def bill_plan(plan: Plan, slots: Sequence[Slot]) -> Plan:
    """Price a plan's bought energy with the daily limits, in time order.

    `slots` are those the plan was made from. The cost and the price of each slot
    become what the energy really costs.
    """
    used = Used()
    for index, (made, slot) in enumerate(zip(plan.slots, slots, strict=False)):
        tier = slot.tier
        if tier is None:
            continue
        counted = made.grid_in * slot.buy
        if slot.quota is not None:
            counted += tier.extra * max(made.grid_in * tier.share - slot.quota, 0.0)
        paid = made.grid_in * slot.buy + used.charge(tier, made.grid_in)
        plan.cost += paid - counted
        price = (
            paid / made.grid_in
            if made.grid_in > 1e-9
            else used.marginal(tier, slot.buy)
        )
        plan.slots[index] = replace(made, buy=price)
    return plan


def next_prices(slots: Sequence[Slot], plan: Plan) -> list[float]:
    """The price of one more kWh in each slot, on top of what the plan buys."""
    if len(slots) != len(plan.slots):
        return [made.buy for made in plan.slots]
    used = Used()
    for made, slot in zip(plan.slots, slots, strict=True):
        used.charge(slot.tier, made.grid_in)
    return [
        made.buy if slot.tier is None else used.marginal(slot.tier, slot.buy)
        for made, slot in zip(plan.slots, slots, strict=True)
    ]


def _plan_score(
    plan: Plan,
    slots: Sequence[Slot],
    spec: BatterySpec,
    limits: Limits,
    keep: float,
) -> float:
    """The true cost of a priced plan, with what it misses counted against it."""
    score = plan.cost - keep * spec.capacity * plan.slots[-1].soc / 100
    for made, slot in zip(plan.slots, slots, strict=False):
        energy = spec.capacity * made.soc / 100
        over = made.grid_in - limits.import_kw * made.hours
        score += max(over, 0.0) * OVER_COST
        if limits.storm_soc:
            short = spec.capacity * limits.storm_soc / 100 - energy
            score += max(short, 0.0) * made.hours * 2.0
        if goal := slot.goal_soc or slot.economic_goal_soc:
            short = spec.capacity * min(goal, spec.max_soc) / 100 - energy
            score += max(short - 0.01, 0.0) * GOAL_COST
    if limits.peak_cost:
        rates = {s.start.month: _peak_cost(s, limits) for s in slots if s.peak_kw}
        score += sum(
            rates[month] * max(kw, 0.0) for month, kw in _peak_over(plan, slots).items()
        )
    return score


def _share_out(
    slots: Sequence[Slot],
    most: Sequence[float],
    first: Sequence[float],
    order: Sequence[int],
) -> list[float | None]:
    """Give each limited slot kWh of its day's limit, never more than the limit.

    `first` is served in time order, then `order` fills the rest up to `most`.
    """
    left = {s.tier.key: s.tier.left for s in slots if s.tier}
    quota: list[float | None] = [0.0 if s.tier else None for s in slots]
    for index, slot in enumerate(slots):
        if slot.tier:
            give = min(first[index], most[index], left[slot.tier.key])
            quota[index] = give
            left[slot.tier.key] -= give
    for index in order:
        tier = slots[index].tier
        if tier:
            have = quota[index] or 0.0
            give = max(min(most[index] - have, left[tier.key]), 0.0)
            quota[index] = have + give
            left[tier.key] -= give
    return quota


def _plan_limited(
    slots: Sequence[Slot],
    flex: Sequence[float],
    spec: BatterySpec,
    limits: Limits,
    make: Callable[[Sequence[Slot]], Plan],
) -> Plan:
    """Try a few ways to share each day's limit and keep the cheapest in truth.

    One of them ignores the limit, so the answer is never worse than that.
    """
    house, most = [], []
    for slot, more in zip(slots, flex, strict=True):
        share = slot.tier.share if slot.tier else 0.0
        need = max(slot.load + more - slot.pv, 0.0)
        may = limits.allow_grid_charge if slot.may_charge is None else slot.may_charge
        room = spec.max_charge * slot.hours if may else 0.0
        house.append(need * share)
        most.append((need + room) * share)
    # Stored energy is valued as the planner itself values it.
    keep = max(min(s.buy for s in slots) * spec.one_way, 0.0)
    best: Plan | None = None
    best_score = float("inf")
    tried: set[tuple[float | None, ...]] = set()

    def consider(quota: Sequence[float | None] | None) -> None:
        nonlocal best, best_score
        if quota is None:
            these = [replace(s, tier=None) for s in slots]
        else:
            key = tuple(None if q is None else round(q, 3) for q in quota)
            if key in tried:
                return
            tried.add(key)
            these = [replace(s, quota=q) for s, q in zip(slots, quota, strict=True)]
        plan = make(these)
        if not plan.slots:
            return
        plan = bill_plan(plan, slots if quota is None else these)
        score = _plan_score(plan, slots, spec, limits, keep)
        if best is None or score < best_score - 1e-9:
            best, best_score = plan, score

    order = range(len(slots))
    none = [0.0] * len(slots)
    consider(None)
    consider([0.0 if s.tier else None for s in slots])
    consider(_share_out(slots, most, house, order))
    consider(_share_out(slots, most, house, order[::-1]))
    totals: dict[str, float] = {}
    for slot, room_kwh in zip(slots, most, strict=True):
        if slot.tier:
            totals[slot.tier.key] = totals.get(slot.tier.key, 0.0) + room_kwh
    even = [
        kwh * min(s.tier.left / totals[s.tier.key], 1.0)
        if s.tier and totals[s.tier.key]
        else 0.0
        for s, kwh in zip(slots, most, strict=True)
    ]
    consider(_share_out(slots, most, even, ()))
    for _ in range(2):
        if best is None:
            break
        bought = [
            made.grid_in * slot.tier.share if slot.tier else 0.0
            for made, slot in zip(best.slots, slots, strict=False)
        ]
        bought += none[len(bought) :]
        consider(_share_out(slots, most, bought, order))
    if best is None:
        return Plan()
    best.reason = explain(best, limits, spec.min_soc)
    return best


def _plan_peaks(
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
    paid for once. Plans over the end of a month pay for a new high in each month.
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
    rates = {s.start.month: _peak_cost(s, limits) for s in slots if s.peak_kw}

    def real_cost(made: Plan) -> float:
        left = spec.capacity * made.slots[-1].soc / 100
        highs = _peak_over(made, slots)
        return made.cost - keep * left + sum(rates[m] * kw for m, kw in highs.items())

    most = _peak_over(make(slots, replace(limits, peak_cost=0.0)), slots)
    half = {month: kw / 2 for month, kw in most.items()}

    def lifted(base: Sequence[Slot], first: Plan) -> Iterator[Plan]:
        """The same plan again, with some new highs for free."""
        over = _peak_over(first, slots)
        # One value for each month, in the order the months come in the slots.
        for lift in sorted(
            {tuple(round(x, 2) for x in m.values()) for m in (over, half, most)}
        ):
            if max(lift, default=0.0) < 0.01:
                continue
            free = dict(zip(over, lift, strict=True))
            yield make(
                [
                    replace(s, peak_kw=s.peak_kw + free[s.start.month])
                    if s.peak_kw
                    else s
                    for s in base
                ],
                limits,
            )

    made = [plan, *lifted(slots, plan)]
    if any(cost != limits.peak_cost for cost in rates.values()):
        # The months of this plan differ in days. These few plans are only a sample,
        # so the ones that weigh both months alike are compared as well.
        alike = [replace(s, peak_cost=None) for s in slots]
        first = make(alike, limits)
        made += [first, *lifted(alike, first)]
    best = plan
    for other in made:
        other.peak_over = sum(_peak_over(other, slots).values())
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
    days = [(sun, use) for weight, sun, use in scenarios if weight > 0]
    days = days or [(1 - sun_short, 1 + load_extra)]
    slots, late = _only_for_goals(
        slots,
        flexes,
        _timing_costs(slots),
        spec,
        limits,
        max(min(sun for sun, _ in days), 0.0),
        max(use for _, use in days),
    )
    keep = max(min(s.buy for s in slots) * spec.one_way, 0.0)
    energy = spec.capacity * clamp(soc, 0.0, 100.0) / 100
    first_cases: list[_FirstCase] = []
    if scenarios:
        protect = _needs_protection(slots, flexes, energy, spec, limits, scenarios)
        future = _average_costs(
            slots,
            flexes,
            late,
            spec,
            limits,
            keep,
            scenarios,
            margin_kwh,
            first_cases if protect else None,
        )
    else:
        worse = _forecast_with_margin(
            slots, flexes, spec, 1 - sun_short, 1 + load_extra, margin_kwh
        )
        future = _future_costs(worse, flexes, late, spec, limits, keep)
    size = spec.capacity / LEVELS
    # Staying put breaks near ties, but holding needs something worth saving for.
    best_later = max(s.buy for s in slots)
    if limits.allow_export:
        best_later = max(best_later, *(s.earns for s in slots))
    sticky = (
        previous != HOLD
        or limits.storm_soc > 0
        or any(s.goal_soc or s.economic_goal_soc for s in slots)
        or best_later > slots[0].buy + HOLD_WORTH
    )
    plan = Plan()
    first_request = 0.0
    for index, slot in enumerate(slots):
        best_total = float("inf")
        best = None
        choices = _choices(limits, slot, flexes[index], spec)
        extra = None
        if index == 0 and first_cases:
            extra = _top_up_option(slot, energy, spec, limits)
            if extra is not None:
                choices.append(extra)
        for option in choices:
            money, penalty, result = _price_step(
                slot, flexes[index], energy, option, spec, limits, late[index]
            )
            if option[0] == EXPORT and min(result[2], result[4]) < 0.01:
                continue  # nothing left to sell
            sun = max(slot.pv - slot.load - flexes[index], 0.0)
            request = result[3]
            if option[0] == CHARGE and result[3] - sun < 0.01:
                room = spec.charge_room(energy, slot.hours)
                if option != extra or sun >= room:
                    continue
                # Surplus can exceed the requested rate. Never ask the
                # inverter for the extra solar energy if it turns cloudy.
                request = min(request, room * option[1])
            if index == 0 and first_cases:
                total = _first_cost(
                    first_cases,
                    option,
                    energy,
                    request,
                    flexes[index],
                    spec,
                    limits,
                    late[index],
                )
            else:
                total = money + penalty + _interpolate(future[index], result[0], size)
            stays = index == 0 and sticky and option[0] == previous
            if stays and previous == HOLD and sun > 0:
                # On paper a hold stores spare sun, as self-use does. Some inverters
                # do not charge during a hold. It goes on only if that is no loss.
                paid, missed, idle = _price_step(
                    slot,
                    flexes[index],
                    energy,
                    option,
                    replace(spec, max_charge=0.0),
                    limits,
                    late[index],
                )
                unfilled = paid + missed + _interpolate(future[index], idle[0], size)
                filled = money + penalty + _interpolate(future[index], result[0], size)
                stays = unfilled <= filled + 1e-9
            if stays:
                total -= 0.005
            if best is None or total < best_total - 1e-9:
                best_total, best = total, (option[0], money, result)
                if index == 0 and slot.hours:
                    first_request = round(request / slot.hours, 2)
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
    plan.charge_kw = first_request if first.action == CHARGE else 0.0
    if first.action in (CHARGE, EXPORT):
        run = first
        for item in plan.slots:
            if item.action != first.action:
                break
            run = item
        plan.target_soc = run.soc
        if first.action == CHARGE and plan.charge_kw < first.charge_kw:
            # The forecast includes extra free solar. Only request the
            # protected level, even on an inverter with a target register.
            plan.target_soc = min(run.soc, slots[0].economic_goal_soc)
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
    """Say what the plan does now, and when it never gets to the storm reserve."""
    storm = limits.storm_soc
    if not storm or max(s.soc for s in plan.slots) >= storm - 1:
        return _explain_now(plan, limits, min_soc)
    buys = limits.allow_grid_charge or any(s.action == CHARGE for s in plan.slots)
    return (
        f"{_explain_now(plan, limits, min_soc, missed=True)}. "
        f"The storm reserve of {storm:.0f}% is out of reach"
        + (
            " in this plan"
            if buys
            else ", because the battery may not charge from the grid"
        )
    )


def _explain_now(
    plan: Plan, limits: Limits, min_soc: float, *, missed: bool = False
) -> str:
    """Describe the planned interval separately from the metered power flows."""
    first = plan.slots[0]
    dearest = max(plan.slots, key=lambda s: s.buy)
    if first.action == CHARGE:
        if plan.charge_kw < first.charge_kw and plan.target_soc:
            return f"If solar falls short, top up to {plan.target_soc:.0f}% before peak prices"
        if missed:
            return "Filling the battery as far as it goes"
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
    if limits.storm_soc and first.action == HOLD and first.soc <= limits.storm_soc:
        if missed:
            return "Keeping the battery charge"
        return "Keeping the battery charge for the storm reserve"
    grid_kw = first.grid_in / first.hours if first.hours else 0.0
    if grid_kw > limits.import_kw + 0.05:
        return (
            f"The house needs {grid_kw:.1f} kW from the grid, "
            f"above the import limit of {limits.import_kw:g} kW"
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
        return (
            "The plan expects to curtail spare solar, as selling is limited or stopped"
        )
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
    fixed: bool = False  # a switch cannot run at a fraction of its rated power
    min_on_s: float = 0.0
    even: bool = False  # price it by the half hour, so that it does not stop and start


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
    return (sun - free) * slot.earns + (kwh - sun) * slot.buy


def _fixed_runs(
    job: Job,
    allowed: Sequence[tuple[float, int, float]],
    parts: Sequence[tuple[int, float, float]],
) -> dict[int, float]:
    """Choose the cheapest feasible blocks for equipment with an on/off switch.

    Each part can carry the full rated power. A last part may finish early,
    but never by reducing the wattage. Only an existing run can be extended
    by less than the minimum or start part way through a split slot.
    """
    by_index = {index: (price, kwh) for price, index, kwh in allowed}
    minimum = max(job.min_on_s, 0.0) * job.kw / 3600
    booked: dict[int, float] = {}
    need = job.kwh

    def adjacent(index: int) -> bool:
        if index == 0:
            return False
        _, previous, hours = parts[index - 1]
        return abs(previous + hours * 3600 - parts[index][1]) < 0.01

    while need > 1e-6:
        best: dict[int, float] = {}
        best_price = float("inf")
        for start in by_index:
            if start in booked:
                continue
            extends = start - 1 in booked and adjacent(start)
            if not extends and start and parts[start - 1][0] == parts[start][0]:
                continue
            target = 0.0 if extends else minimum
            if job.contiguous:
                target = max(need, minimum)
            if target > need + 1e-6:
                continue
            block: dict[int, float] = {}
            energy = cost = 0.0
            i = start
            while i in by_index and i not in booked:
                if i > start and not adjacent(i):
                    break
                price, possible = by_index[i]
                block[i] = min(need - energy, possible)
                energy += block[i]
                cost += price * block[i]
                if energy + 1e-6 >= target:
                    if cost / energy < best_price - 1e-9:
                        best, best_price = block, cost / energy
                    break
                i += 1
        if not best:
            break
        booked.update(best)
        need -= sum(best.values())
    return booked


def _bought(kwh: float, sun: float) -> float:
    """The part of a job's energy in a slot that comes from the grid."""
    return (kwh - min(sun, kwh)) / kwh


def _blended(
    job: Job,
    allowed: Sequence[tuple[float, int, float]],
    slots: Sequence[Slot],
    parts: Sequence[tuple[int, float, float]],
    sun: Sequence[float],
    spent: Used,
) -> list[tuple[float, int, float]]:
    """Prices for a run or a switch, which cannot be split at a daily limit.

    Each period's price is the average the job would pay if all it needs there
    took from what is left of the limit.
    """
    wanted: dict[str, float] = {}
    for _, index, kwh in allowed:
        if tier := slots[parts[index][0]].tier:
            take = kwh * _bought(kwh, sun[index]) * tier.share
            wanted[tier.key] = wanted.get(tier.key, 0.0) + take
    found = []
    for base, index, kwh in allowed:
        price = base
        tier = slots[parts[index][0]].tier
        if tier and wanted[tier.key] > 0:
            need = min(job.kwh * tier.share, wanted[tier.key])
            room = max(tier.left - spent.kwh.get(tier.key, 0.0), 0.0)
            over = max(need - room, 0.0) / need if need else 0.0
            price += tier.extra * tier.share * over * _bought(kwh, sun[index])
        if job.max_price is None or price <= job.max_price:
            found.append((price, index, kwh))
    return found


def _by_half_hour(
    allowed: Sequence[tuple[float, int, float]],
    parts: Sequence[tuple[int, float, float]],
) -> list[tuple[float, int, float]]:
    """Give the short steps of one half hour the same, average price."""
    halves: dict[int, tuple[float, float]] = {}
    for price, index, kwh in allowed:
        half = int(parts[index][1] // 1800)
        cost, whole = halves.get(half, (0.0, 0.0))
        halves[half] = cost + price * kwh, whole + kwh
    found = []
    for _, index, kwh in allowed:
        cost, whole = halves[int(parts[index][1] // 1800)]
        found.append((cost / whole, index, kwh))
    return found


def _cheapest_first(
    job: Job,
    allowed: Sequence[tuple[float, int, float]],
    slots: Sequence[Slot],
    parts: Sequence[tuple[int, float, float]],
    sun: Sequence[float],
    spent: Used,
) -> dict[int, float]:
    """Fill a job that can run at any power, with the limits counted as it goes."""
    room = {index: (price, kwh) for price, index, kwh in allowed}
    used = dict(spent.kwh)
    booked: dict[int, float] = {}
    need = job.kwh
    while need > 1e-6 and room:
        offers = []
        for index, (base, kwh) in room.items():
            price = base
            tier = slots[parts[index][0]].tier
            take = min(kwh, need)
            bought = _bought(kwh, sun[index])
            if tier and tier.share * bought > 0:
                free = tier.left - used.get(tier.key, 0.0)
                if free > 1e-6:
                    take = min(take, free / (tier.share * bought))
                else:
                    price += tier.extra * tier.share * bought
            offers.append((price, index, take))
        price, index, take = min(offers)
        if job.max_price is not None and price > job.max_price:
            del room[index]
            continue
        booked[index] = booked.get(index, 0.0) + take
        need -= take
        tier = slots[parts[index][0]].tier
        base, kwh = room[index]
        if tier:
            used[tier.key] = (
                used.get(tier.key, 0.0) + take * _bought(kwh, sun[index]) * tier.share
            )
        if kwh - take <= 1e-6:
            del room[index]
        else:
            room[index] = (base, kwh - take)
    return booked


def schedule(
    jobs: Sequence[Job],
    slots: Sequence[Slot],
    spare: Sequence[float],
    import_kw: float = 100.0,
    grid_in: Sequence[float] | None = None,
    lost: Sequence[float] | None = None,
    *,
    flexible_reserve: Sequence[float] | None = None,
    counted: Sequence[float] | None = None,
) -> tuple[list[Booking], list[float]]:
    """Book jobs, in order, into the cheapest slots.

    spare is the kWh each slot would otherwise export, and lost is the part of it
    the export limit would throw away, which is free. Returns the bookings and the
    total kWh they add to each slot. flexible_reserve is the equivalent kWh
    above the planned average that earlier cars can draw when starting. counted
    is the kWh of grid use that already counts against a daily limit, if that is
    not grid_in.
    """
    # Split at deadlines before sharing sun and grid headroom. Two jobs due
    # halfway through a slot must share only the first half's available energy.
    deadlines = {job.latest.timestamp() for job in jobs if job.latest is not None}
    parts: list[tuple[int, float, float]] = []
    left, free, used, pending = [], [], [], []
    for original, slot in enumerate(slots):
        if slot.hours <= 0:
            continue
        begin = slot.start.timestamp()
        end = begin + slot.hours * 3600
        cuts = sorted(t for t in deadlines if begin < t < end)
        for start, until in pairwise([begin, *cuts, end]):
            hours = (until - start) / 3600
            share = hours / slot.hours
            parts.append((original, start, hours))
            left.append(spare[original] * share)
            free.append(lost[original] * share if lost is not None else 0.0)
            used.append(grid_in[original] * share if grid_in is not None else 0.0)
            pending.append(
                flexible_reserve[original] * share
                if flexible_reserve is not None
                else 0.0
            )
    total = [0.0] * len(slots)
    bookings = []
    spent = Used()
    for slot, kwh in zip(slots, counted or grid_in or [], strict=False):
        spent.charge(slot.tier, kwh)
    for job in jobs:
        allowed = []
        for index, (original, start, hours) in enumerate(parts):
            slot = slots[original]
            if job.latest and start >= job.latest.timestamp():
                continue
            if job.earliest and slot.start.timestamp() < job.earliest.timestamp():
                continue
            headroom = max(import_kw * hours - used[index], 0.0) + left[index]
            if job.fixed:
                # A car with little energy left may still start at full speed.
                # Other adjustable jobs can share power, a switch cannot.
                headroom = max(0.0, headroom - pending[index])
            kwh = min(job.kw * hours, headroom)
            if job.solar_only:
                kwh = min(kwh, left[index])
                if kwh < job.kw * hours * 0.5:
                    continue
            if job.fixed and kwh + 1e-9 < job.kw * hours:
                continue
            if kwh <= 0:
                continue
            price = slot_cost(slot, left[index], kwh, free[index]) / kwh
            if (
                job.max_price is not None
                and price > job.max_price
                and not (slot.tier and slot.tier.extra < 0)
            ):
                continue
            allowed.append((price, index, kwh))
        limited = any(slots[parts[i][0]].tier for _, i, _ in allowed)
        greedy = limited and not job.fixed and not job.contiguous
        if limited and not greedy:
            allowed = _blended(job, allowed, slots, parts, left, spent)
        booked: dict[int, float] = {}
        need = job.kwh
        if job.fixed:
            booked = _fixed_runs(job, allowed, parts)
            need -= sum(booked.values())
        elif job.contiguous:
            booked = _best_run(allowed, need)
            need -= sum(booked.values())
        elif greedy:
            booked = _cheapest_first(job, allowed, slots, parts, left, spent)
            need -= sum(booked.values())
        else:
            if job.even:
                allowed = _by_half_hour(allowed, parts)
            for _, index, kwh in sorted(allowed):
                if need <= 1e-6:
                    break
                booked[index] = min(kwh, need)
                need -= booked[index]
        cost = 0.0
        combined: dict[int, float] = {}
        for index, kwh in booked.items():
            original = parts[index][0]
            # Charge only for actual runtime. Reserve the full instantaneous
            # draw, so another switch cannot reuse it at the start of a slot.
            draw = job.kw * parts[index][2] if job.fixed else kwh
            if not job.fixed:
                pending[index] += max(job.kw * parts[index][2] - kwh, 0.0)
            cost += slot_cost(slots[original], left[index], draw, free[index]) * (
                kwh / draw
            )
            sun = min(left[index], draw)
            cost += spent.charge(slots[original].tier, draw - sun) * (kwh / draw)
            left[index] -= sun
            free[index] = max(free[index] - sun, 0.0)
            used[index] += draw - sun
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
        # A car ahead of the battery comes before what the battery buys.
        counted=[max(s.load - s.pv, 0.0) for s in plan.slots]
        if any(s.tier for s in slots)
        else None,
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
    # A short switch run can occupy the full available power at the start of
    # the interval. The second group sees the battery plan's average kWh, so
    # subtract any unrepresented draw before allowing simultaneous starts.
    pending = [0.0] * len(slots)
    for job, booking in zip(first, early, strict=True):
        for i, kwh in booking.slots.items():
            extra = max(job.kw * slots[i].hours - kwh, 0.0)
            if not job.fixed:
                pending[i] += extra
                continue
            used[i] += max(extra - left[i], 0.0)
            left[i] = max(left[i] - extra, 0.0)
            wasted[i] = max(wasted[i] - extra, 0.0)
    late, more = schedule(
        rest, slots, left, import_kw, used, wasted, flexible_reserve=pending
    )  # `used` already holds what the first jobs take from the grid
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
