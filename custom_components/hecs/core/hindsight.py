# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hindsight: what a finished day would have cost with everything known in advance.

Each night the day is planned again, this time with the sun and the house use that
really happened. The gap between that and what was paid is the money a better guess
would have saved. Where the gap came from decides how careful the next plan is.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .allowance import Used
from .battery import BatterySpec
from .ewma import clamp
from .ledger import HourRow
from .planner import SELF_USE, Limits, Slot, plan_battery, step

MIN_HOURS = 20
# A price counts as dear when it is this far above the cheapest of the day.
DEAR = 1.15
KEEP_DAYS = 30
# Caution moves this much on the worst kind of day, and no further than the limits.
STEP = 0.04
LOW, HIGH = 0.6, 1.6
# Who ran the battery on a judged day. Empty when nobody knows, as on a day
# caught up from history.
HECS_RAN, OTHERS_RAN = "hecs", "other"


@dataclass(frozen=True)
class Hindsight:
    """One day, three ways. Money is for energy only; the daily charge is left out.

    `paid` is the day as billed. The other two are placed against it after counting
    what each way left in the battery for the next morning.
    """

    day: str
    paid: float  # what happened
    perfect: float  # the least it could have cost
    simple: float  # sun first, then battery, then grid, with no planning
    short: float  # lost by running out and buying at a dear price
    spare: float  # lost by buying or keeping more than the day needed
    run_by: str = ""  # HECS_RAN, OTHERS_RAN or unknown

    @property
    def lost(self) -> float:
        """What knowing the day in advance would have saved."""
        return max(self.paid - self.perfect, 0.0)

    @property
    def score(self) -> float | None:
        """Share of the possible saving that was won, 0 to 100.

        None when planning could not have changed the bill, as on a flat price.
        """
        room = self.simple - self.perfect
        if room < 0.01:
            return None
        return clamp(100 * (self.simple - self.paid) / room, 0.0, 100.0)

    def dump(self) -> list[Any]:
        """Compact form for storage."""
        return [
            self.day,
            *(
                round(v, 4)
                for v in (self.paid, self.perfect, self.simple, self.short, self.spare)
            ),
            self.run_by,
        ]

    @classmethod
    def restore(cls, data: Any) -> Hindsight | None:
        """Rebuild from storage; None when the record is damaged."""
        if (
            not isinstance(data, list)
            or len(data) not in (6, 7)
            or not isinstance(data[0], str)
        ):
            return None
        numbers = data[1:6]
        if any(isinstance(v, bool) or not isinstance(v, int | float) for v in numbers):
            return None
        run_by = data[6] if len(data) == 7 else ""
        if run_by not in (HECS_RAN, OTHERS_RAN):
            run_by = ""
        paid, perfect, simple, short, spare = (float(v) for v in numbers)
        return cls(data[0], paid, perfect, simple, short, spare, run_by)


def _energy_cost(slots: Sequence[Slot], grid: Sequence[tuple[float, float]]) -> float:
    used = Used()
    return sum(
        bought * slot.buy + used.charge(slot.tier, bought) - sold * slot.sell
        for slot, (bought, sold) in zip(slots, grid, strict=True)
    )


def look_back(
    day: str,
    rows: Sequence[HourRow],
    slots: Sequence[Slot],
    later: Sequence[Slot],
    start_soc: float,
    spec: BatterySpec,
    limits: Limits,
) -> Hindsight | None:
    """Judge one finished day.

    `rows` are the measured hours and `slots` the same hours as the planner sees
    them: real sun, real use, the prices of the day. `later` is what comes after
    midnight, so the perfect plan does not empty the battery for no reason.
    """
    if len(rows) != len(slots) or spec.capacity <= 0:
        return None
    if sum(1 for row in rows if row.complete) < MIN_HOURS:
        return None
    if any(b.ts - a.ts != 3600 for a, b in itertools.pairwise(rows)):
        return None  # an hour is missing, so the battery cannot be followed
    end_soc = next((r.soc for r in reversed(rows) if r.soc is not None), None)
    if end_soc is None:
        return None
    start = spec.capacity * clamp(start_soc, 0.0, 100.0) / 100
    ahead = [*slots, *later]
    refund = spec.one_way * max(min(s.buy for s in ahead), 0.0)

    def after(energy: float) -> float:
        """The least the hours after midnight can cost, starting with this much.

        This is what makes a battery left full for tomorrow count for what it is
        worth, and not as money thrown away today.
        """
        if later:
            rest = plan_battery(later, 100 * energy / spec.capacity, spec, limits)
            if len(rest.slots) == len(later):
                cost = _energy_cost(
                    later, [(s.grid_in, s.grid_out) for s in rest.slots]
                )
                return cost - spec.capacity * rest.slots[-1].soc / 100 * refund
        return -energy * refund

    paid = _energy_cost(slots, [(r.grid_in, r.grid_out) for r in rows])
    paid_all = paid + after(spec.capacity * end_soc / 100)

    energy, flows = start, []
    for slot in slots:
        energy, bought, sold, _, _ = step(
            slot, 0.0, energy, SELF_USE, 0.0, spec, limits
        )
        flows.append((bought, sold))
    simple_all = _energy_cost(slots, flows) + after(energy)

    plan = plan_battery(ahead, 100 * start / spec.capacity, spec, limits)
    done = plan.slots[: len(slots)]
    if len(done) < len(slots):
        return None
    best_all = _energy_cost(slots, [(s.grid_in, s.grid_out) for s in done]) + after(
        spec.capacity * done[-1].soc / 100
    )
    lost = max(paid_all - min(best_all, simple_all), 0.0)

    # What a kWh really cost in each hour, with the daily limits counted.
    used, prices = Used(), []
    for row, slot in zip(rows, slots, strict=True):
        price = slot.buy
        if slot.tier:
            extra = used.charge(slot.tier, row.grid_in)
            price = (
                slot.buy + extra / row.grid_in
                if row.grid_in > 1e-9
                else used.marginal(slot.tier, slot.buy)
            )
        prices.append(price)
    cheapest = min(prices)
    # A price below zero must not make every other hour look dear.
    dear_from = cheapest + abs(cheapest) * (DEAR - 1) + 0.005
    refill = max(cheapest, 0.0) / spec.one_way**2  # stored cheap power, after losses
    short = spare = 0.0
    for row, price, ideal in zip(rows, prices, done, strict=True):
        # Power bought to run the house, and power bought to fill the battery.
        needed = min(row.grid_in, max(row.load - row.pv, 0.0))
        planned = min(ideal.grid_in, max(ideal.load - ideal.pv, 0.0))
        filled = (row.grid_in - needed) - (ideal.grid_in - planned)
        # More filling than the best plan did is power nobody needed.
        spare += max(filled, 0.0) * max(price, 0.0)
        if price <= dear_from:
            # In a cheap hour, buying for the house kept the battery back for nothing.
            spare += max(needed - planned, 0.0) * max(price, 0.0)
        elif needed > planned:
            short += (needed - planned) * max(price - refill, 0.0)
    short = min(short, lost)
    # The rest of the gap has other causes, such as timing. It teaches nothing here.
    spare = min(spare, lost - short)
    simple = paid + simple_all - paid_all
    return Hindsight(
        day,
        round(paid, 4),
        round(paid - lost, 4),
        round(simple, 4),
        round(short, 4),
        round(spare, 4),
    )


@dataclass
class Trim:
    """How much more or less careful to be than the sums say.

    The sums start from the learned forecast error. If the days keep running short,
    that error is being underrated, and the plan is made more careful. If they keep
    ending with bought power nobody needed, it is made less careful. One day moves
    it a little; no run of days moves it past the limits.
    """

    value: float = 1.0
    days: int = 0

    def learn(self, look: Hindsight) -> float:
        """Apply one day. Returns the change."""
        room = max(look.simple - look.perfect, abs(look.simple), 0.01)
        if look.lost < 0.05 * room:
            return 0.0  # a day that went well teaches nothing new
        lean = (look.short - look.spare) / look.lost
        old = self.value
        self.value = clamp(old * (1 + STEP * lean), LOW, HIGH)
        self.days += 1
        return self.value - old

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {"value": round(self.value, 4), "days": self.days}

    def load(self, data: Any) -> None:
        """Restore from storage."""
        if not isinstance(data, dict):
            return
        value, days = data.get("value"), data.get("days")
        if isinstance(value, int | float) and not isinstance(value, bool):
            self.value = clamp(float(value), LOW, HIGH)
        if isinstance(days, int) and not isinstance(days, bool):
            self.days = max(days, 0)


def remember(history: list[Hindsight], look: Hindsight) -> list[Hindsight]:
    """Add a day, replacing an older verdict on the same day."""
    kept = [h for h in history if h.day != look.day]
    return sorted([*kept, look], key=lambda h: h.day)[-KEEP_DAYS:]


def totals(history: Sequence[Hindsight]) -> tuple[float, float | None]:
    """(money lost, score) over the kept days."""
    lost = sum(h.lost for h in history)
    room = sum(h.simple - h.perfect for h in history)
    if room < 0.01:
        return lost, None
    won = sum(h.simple - h.paid for h in history)
    return lost, clamp(100 * won / room, 0.0, 100.0)


def by_runner(history: Sequence[Hindsight]) -> dict[str, tuple[int, float | None]]:
    """(days, score) for the days HECS ran the battery, and for the other days.

    The same yardstick for both, so a battery run by its own app or by the power
    company can be held against HECS on the same house.
    """
    found = {}
    for who in (HECS_RAN, OTHERS_RAN):
        days = [h for h in history if h.run_by == who]
        found[who] = (len(days), totals(days)[1])
    return found


def reason(look: Hindsight, sun_miss: float | None, use_miss: float | None) -> str:
    """The main cause of the gap, in plain words, without any money in it."""
    room = max(look.simple - look.perfect, abs(look.simple), 0.01)
    if look.lost < 0.05 * room:
        return "The plan was close to the best the day allowed"
    parts = []
    if max(look.short, look.spare) < 0.2 * look.lost:
        parts.append("the battery could have been timed better")
    elif look.short >= look.spare:
        parts.append("the battery ran short and power was bought at a dear price")
    else:
        parts.append("more was bought or kept back than the day needed")
    if sun_miss is not None and abs(sun_miss) >= 0.15:
        word = "more" if sun_miss > 0 else "less"
        parts.append(f"there was {abs(sun_miss):.0%} {word} sun than forecast")
    if use_miss is not None and abs(use_miss) >= 0.15:
        word = "more" if use_miss > 0 else "less"
        parts.append(f"the house used {abs(use_miss):.0%} {word} than expected")
    text = "; ".join(parts)
    return text[0].upper() + text[1:]
