# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Puts ways of planning the battery through the same weeks and counts the money.

python dev/backtest.py               every house, 45 days each
python dev/backtest.py --days 20     a shorter run
python dev/backtest.py --json        the numbers, for a script

Every way sees the same forecast, and the forecast is wrong the way real ones are:
whole days come out cloudier or busier than promised, and single hours wobble on top.
The real planner from `custom_components/hecs/core` makes each decision, once an hour,
and the decision is then played against what really happened.

Two fixed marks frame the result. "No planning" is a battery that only soaks up spare
sun. "Perfect" is the same planner told the future. The score is how much of the gap
between them a way of planning wins.

This is how a change to the planner earns its place: it has to win here first.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import exp, sqrt
from pathlib import Path
from random import Random
from statistics import pstdev

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "custom_components" / "hecs")]

from core.battery import BatterySpec
from core.ewma import clamp
from core.hindsight import Trim, look_back
from core.ledger import HourRow
from core.planner import (
    SELF_USE,
    Limits,
    Slot,
    caution,
    plan_battery,
    step,
    three_days,
)

HORIZON = 36
START = datetime(2026, 1, 1, tzinfo=UTC)
SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
ROOT3 = sqrt(3)
LEARNERS = ("learned", "tuned")

WAYS = {
    "none": "No planning",
    "expected": "Trust the forecast",
    "careful": "One worse day (1.1)",
    "learned": "One worse day, tuned by hindsight",
    "three": "Average of three days",
    "tuned": "Three days, tuned by hindsight",
    "nine": "Average of nine days",
    "perfect": "Perfect",
}


@dataclass(frozen=True)
class House:
    """One house, one plan, one season."""

    name: str
    cheap: tuple[int, int, float]  # from hour, to hour, price
    peak: tuple[int, int, float]
    other: float
    sell: float
    sun: float  # kWh on a clear day
    use: float  # kWh on a usual day
    export: bool = False

    def buy(self, hour: int) -> float:
        """Price for an hour of the day."""
        for start, end, price in (self.cheap, self.peak):
            inside = start <= hour < end if start < end else hour >= start or hour < end
            if inside:
                return price
        return self.other


HOUSES = [
    House("Cheap at midday, summer", (9, 15, 0.09), (15, 21, 0.55), 0.24, 0.02, 34, 18),
    House("Cheap at midday, winter", (9, 15, 0.09), (15, 21, 0.55), 0.24, 0.02, 14, 22),
    House("Cheap at night, summer", (22, 7, 0.17), (15, 21, 0.48), 0.30, 0.05, 34, 18),
    House("Cheap at night, winter", (22, 7, 0.17), (15, 21, 0.48), 0.30, 0.05, 14, 22),
    House(
        "Night rate, good export",
        (0, 5, 0.08),
        (16, 19, 0.36),
        0.30,
        0.15,
        20,
        16,
        True,
    ),
    House("Small solar, big evening", (9, 15, 0.09), (15, 21, 0.55), 0.24, 0.02, 9, 26),
]

SUN_SHAPE = [max(0.0, 1 - ((h + 0.5 - 12.5) / 6.5) ** 2) for h in range(24)]
USE_SHAPE = [
    0.35 if h < 6 else 0.9 if h < 9 else 0.55 if h < 17 else 1.6 if h < 22 else 0.6
    for h in range(24)
]
# (share of days, sun promised against a clear day, how wrong the promise can be)
WEATHER = [(0.5, 1.0, 0.08), (0.3, 0.65, 0.30), (0.2, 0.30, 0.40)]


@dataclass
class World:
    """What was promised and what happened, hour by hour."""

    promised: list[Slot]
    real: list[Slot]
    sun_std: float
    use_std: float


def build(house: House, days: int, seed: int) -> World:
    """The weather and the people, the same for every way of planning."""
    rng = Random(seed)
    sun_total, use_total = sum(SUN_SHAPE), sum(USE_SHAPE)
    promised, real, sun_err, use_err = [], [], [], []
    for day in range(days + 2):
        roll, kind = rng.random(), WEATHER[-1]
        for candidate in WEATHER:
            if roll < candidate[0]:
                kind = candidate
                break
            roll -= candidate[0]
        _, cloud, wrong = kind
        sun_day = clamp(exp(rng.gauss(0, wrong)), 0.1, 1.15 / cloud)
        use_day = exp(rng.gauss(0, 0.15))
        sun_err.append(sun_day - 1)
        use_err.append(use_day - 1)
        for hour in range(24):
            when = START + timedelta(days=day, hours=hour)
            sun = house.sun * cloud * SUN_SHAPE[hour] / sun_total
            use = house.use * USE_SHAPE[hour] / use_total
            buy = house.buy(hour)
            promised.append(Slot(when, 1.0, sun, use, buy, house.sell))
            real.append(
                Slot(
                    when,
                    1.0,
                    sun * sun_day * exp(rng.gauss(0, 0.15)),
                    use * use_day * exp(rng.gauss(0, 0.25)),
                    buy,
                    house.sell,
                )
            )
    return World(promised, real, pstdev(sun_err), pstdev(use_err))


def settings(way: str, ahead: list[Slot], world: World, trim: float) -> dict:
    """What each way tells the planner about how wrong the forecast may be."""
    sun, use = world.sun_std, world.use_std
    if way in ("careful", "learned"):
        prices = [s.buy for s in ahead]
        worst = caution(max(prices) - min(prices), min(prices) * 0.2 + 0.005)
        share = worst / 2**0.5 * trim
        return {
            "sun_short": clamp(share * sun, 0.0, 0.6),
            "load_extra": clamp(share * use, 0.0, 0.5),
        }
    if way == "three":
        return {"scenarios": three_days(sun, use)}
    if way == "tuned":
        return {"scenarios": three_days(sun, use, trim)}
    if way == "nine":
        nodes = [(1 / 6, -ROOT3), (2 / 3, 0.0), (1 / 6, ROOT3)]
        return {
            "scenarios": [
                (ws * wu, 1 + ns * sun, 1 + nu * use)
                for ws, ns in nodes
                for wu, nu in nodes
            ]
        }
    return {}


def run(job: tuple[House, str, int, int]) -> tuple[str, str, float, float]:
    """One house, one way. Returns (house, way, cost a day, caution at the end)."""
    house, way, days, seed = job
    world = build(house, days, seed)
    limits = Limits(allow_export=house.export)
    energy = start = SPEC.capacity * 0.3
    cost, previous, trim = 0.0, None, Trim()
    rows: list[HourRow] = []
    day_start_soc = 30.0
    for index in range(days * 24):
        truth = world.real[index]
        if way == "none":
            action, fraction = SELF_USE, 0.0
        else:
            source = world.real if way == "perfect" else world.promised
            ahead = source[index : index + HORIZON]
            plan = plan_battery(
                ahead,
                100 * energy / SPEC.capacity,
                SPEC,
                limits,
                previous=previous,
                **settings(way, ahead, world, trim.value),
            )
            action, fraction = plan.action, plan.charge_kw / SPEC.max_charge
            previous = action
        energy, bought, sold, _, _ = step(
            truth, 0.0, energy, action, fraction, SPEC, limits
        )
        cost += bought * truth.buy - sold * truth.sell
        if way not in LEARNERS:
            continue
        rows.append(
            HourRow(
                ts=int(truth.start.timestamp()),
                pv=truth.pv,
                load=truth.load,
                grid_in=bought,
                grid_out=sold,
                seconds=3600.0,
                soc=100 * energy / SPEC.capacity,
            )
        )
        if len(rows) == 24:
            first = index - 23
            look = look_back(
                truth.start.date().isoformat(),
                rows,
                world.real[first : index + 1],
                world.promised[index + 1 : index + 25],
                day_start_soc,
                SPEC,
                limits,
            )
            if look:
                trim.learn(look)
            rows, day_start_soc = [], 100 * energy / SPEC.capacity
    cheapest = min(house.cheap[2], house.other)
    cost -= (energy - start) * max(cheapest, 0.0) / SPEC.one_way
    return house.name, way, cost / days, trim.value


def main() -> None:
    """Run every house every way, and print who won."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--ways", default=",".join(WAYS))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    ways = [w for w in args.ways.split(",") if w in WAYS]
    for needed in ("none", "perfect"):
        if needed not in ways:
            ways.append(needed)
    jobs = [
        (house, way, args.days, seed)
        for house in HOUSES
        for way in ways
        for seed in range(args.seeds)
    ]
    with ProcessPoolExecutor() as pool:
        results = list(pool.map(run, jobs))
    costs: dict[tuple[str, str], list[float]] = {}
    trims: dict[tuple[str, str], list[float]] = {}
    for name, way, cost, trim in results:
        costs.setdefault((name, way), []).append(cost)
        if way in LEARNERS:
            trims.setdefault((name, way), []).append(trim)
    mean = {key: sum(v) / len(v) for key, v in costs.items()}
    report: dict[str, dict[str, dict[str, float]]] = {}
    won: dict[str, float] = {}
    whole = 0.0
    for house in HOUSES:
        none, perfect = mean[house.name, "none"], mean[house.name, "perfect"]
        room = none - perfect
        report[house.name] = {}
        whole += room
        for way in ways:
            cost = mean[house.name, way]
            score = 100 * (none - cost) / room if room > 0.005 else 0.0
            report[house.name][way] = {"cost": round(cost, 3), "score": round(score, 1)}
            won[way] = won.get(way, 0.0) + none - cost
    # Money over all houses, so a house with nothing to win cannot swing the result.
    report["All houses"] = {
        way: {
            "cost": round(-won[way] / len(HOUSES), 3),
            "score": round(100 * won[way] / whole, 1),
        }
        for way in ways
    }
    if args.json:
        print(json.dumps(report, indent=2))
        return
    total = report.pop("All houses")
    for name, table in report.items():
        print(f"\n{name}")
        for way, row in table.items():
            extra = ""
            if (name, way) in trims:
                ended = trims[name, way]
                extra = f"   caution ended at {sum(ended) / len(ended):.2f}"
            print(
                f"  {WAYS[way]:<36}{row['cost']:>8.2f} a day"
                f"{row['score']:>7.0f}%{extra}"
            )
    print(f"\nAll houses, {args.days} days x {args.seeds} runs each")
    for way in ways:
        saved = -total[way]["cost"]
        print(f"  {WAYS[way]:<36}{saved:>8.2f} saved a day{total[way]['score']:>7.1f}%")


if __name__ == "__main__":
    main()
