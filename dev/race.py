# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Races three identical houses through the same month in a few minutes.

python dev/race.py             four weeks of summer
python dev/race.py --month 7   the same in winter (the house is in Canberra)

1. Timers: the battery looks after itself, everything else runs on habit.
2. HECS runs the battery only.
3. HECS runs the battery, the car, the pool pump and the hot water.

The controllers are the real ones from `custom_components/hecs/core`, and they only
see a forecast that is wrong by up to a fifth. The sun, the weather and the people are
the same in all three houses.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import repeat
from pathlib import Path
from random import Random
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [
    str(ROOT / "custom_components" / "hecs"),
    str(ROOT / "dev" / "custom_components" / "sim_house"),
]

from core import ev, loads
from core.battery import BatterySpec
from core.load import LoadModel
from core.planner import (
    CHARGE,
    HOLD,
    SELF_USE,
    Job,
    Limits,
    Slot,
    plan_battery,
    schedule,
    spare_energy,
    three_days,
)
from core.tariff import Tariff, Window, parse_time
from model import (
    AUTO,
    House,
    habits,
)
from model import CHARGE as SIM_CHARGE
from model import HOLD as SIM_HOLD

STEP_S = 60
ZONE = ZoneInfo("Australia/Sydney")
PLACE = (-35.31, 149.12)
SPEC = BatterySpec(13.5, 5.0, 5.0, min_soc=10, round_trip=0.9)
LIMITS = Limits(import_kw=14.0, reserve_soc=10.0)
SIM_MODE = {SELF_USE: AUTO, HOLD: SIM_HOLD, CHARGE: SIM_CHARGE}


def tariff() -> Tariff:
    """The power plan of the demo house."""
    settings = json.loads((ROOT / "dev" / "hecs_settings.json").read_text())
    plan = settings["options"]["plan"]
    return Tariff(
        plan["plan_name"],
        plan["base_rate"],
        [
            Window(w["name"], w["rate"], parse_time(w["start"]), parse_time(w["end"]))
            for w in plan["windows"]
        ],
        export_rate=plan["export_rate"],
        supply_per_day=plan["supply"],
    )


@dataclass
class Score:
    """What the month came to."""

    cost: float = 0.0
    bought: float = 0.0
    sold: float = 0.0
    car: float = 0.0
    pool_hours: float = 0.0
    water: float = 0.0
    lowest_car: float = 100.0


@dataclass
class Racer:
    """One house and whoever is in charge of it."""

    name: str
    battery: bool
    things: bool
    house: House = field(default_factory=lambda: House(*PLACE))
    score: Score = field(default_factory=Score)
    learned: LoadModel = field(default_factory=LoadModel)
    prices: Tariff = field(default_factory=tariff)
    hours: dict[int, float] = field(default_factory=dict)
    temps: dict[int, float] = field(default_factory=dict)
    plan: Any = None
    bookings: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Give it the same controllers as the integration."""
        self.car = ev.CarController(ev.CarSpec("car", "Car"))
        self.loads = {
            "pool": loads.LoadController(
                loads.LoadSpec("pool", "Pool", 1.1, daily_minutes=240)
            ),
            "hot_water": loads.LoadController(
                loads.LoadSpec("hot_water", "Hot water", 2.4, daily_minutes=150)
            ),
        }

    # ------------------------------------------------------------- what it knows

    def slots(self, now: datetime) -> list[Slot]:
        """The next 36 hours, with a forecast that is wrong in its own way each day."""
        result = []
        for index in range(72):
            when = now + timedelta(minutes=30 * index)
            middle = when + timedelta(minutes=15)
            wrong = Random(when.toordinal() * 13).uniform(0.8, 1.2)
            sun = self.house.panels(middle, 0, 5.0) + self.house.panels(middle, 270, 5)
            warm = self.house.temperature(middle)
            use = self.learned.predict(when.hour, when.weekday() >= 5, warm)
            result.append(
                Slot(
                    when,
                    0.5,
                    sun * wrong / 2,
                    use / 2,
                    self.prices.import_rate(when),
                    self.prices.export_price(when),
                )
            )
        return result

    def jobs(self, now: datetime) -> list[Job]:
        """What has to run, and by when."""
        house, found = self.house, []
        need = ev.energy_needed(60, house.car_soc, 80)
        if house.switches.plugged and need > 0.2:
            ready = now.replace(hour=7, minute=0)
            ready += timedelta(days=1) if ready <= now else timedelta()
            found.append(Job("car", 7.36, need, latest=ready))
        midnight = now.replace(hour=0, minute=0) + timedelta(days=1)
        for key, load in self.loads.items():
            left = load.spec.daily_minutes - load.minutes_today
            if left > 1:
                kwh = load.spec.kw * left / 60
                found.append(Job(key, load.spec.kw, kwh, latest=midnight))
        return found

    def think(self, now: datetime) -> None:
        """Make a plan, as the coordinator does."""
        slots, soc = self.slots(now), self.house.soc
        options = {
            "scenarios": three_days(0.1, self.learned.relative_std),
            "previous": self.plan.action if self.plan else None,
        }
        self.plan = plan_battery(slots, soc, SPEC, LIMITS, **options)
        if self.things and (jobs := self.jobs(now)):
            bookings, flex = schedule(
                jobs,
                slots,
                spare_energy(self.plan),
                LIMITS.import_kw,
                [s.grid_in for s in self.plan.slots],
            )
            self.bookings = {b.key: b for b in bookings}
            self.plan = plan_battery(slots, soc, SPEC, LIMITS, flex=flex, **options)

    # -------------------------------------------------------------- what it does

    def control(self, now: datetime) -> None:
        """Turn the plan into switches."""
        house, plan = self.house, self.plan
        mode, kw = plan.action, plan.charge_kw
        if mode == CHARGE and house.soc >= (plan.target_soc or 100):
            mode = HOLD
        house.switches.mode, house.switches.charge_kw = SIM_MODE[mode], kw
        if not self.things:
            return
        ts = now.timestamp()
        site = ev.SiteState(
            ts,
            export_kw=max(-house.grid, 0),
            import_kw=max(house.grid, 0),
            battery_in_kw=max(house.battery, 0),
            battery_out_kw=max(-house.battery, 0),
            battery_soc=house.soc,
            import_limit_kw=14,
            grid_charging_kw=max(house.grid, 0) if mode == CHARGE else 0,
        )
        s = house.switches
        spare = ev.spare_for_cars(site, house.car + house.pool + house.water)
        state = ev.CarState(
            s.plugged, house.car > 0.3, house.car, house.car_soc, home=True
        )
        order = self.car.decide(
            ev.SMART, state, site, spare, booked=self.booked("car", now)
        )
        if order.on is not None:
            s.car_on = order.on
        if order.on:
            s.car_amps = order.amps
            spare -= order.amps * 0.23
        for key, load in self.loads.items():
            is_on = getattr(s, key)
            load.observe(ts, is_on)
            wish = load.decide(
                loads.SMART, ts, is_on, spare, booked=self.booked(key, now)
            )
            if wish.on is not None:
                setattr(s, key, wish.on)
            if wish.on or (is_on and load.ours):
                spare -= load.spec.kw

    def booked(self, key: str, now: datetime) -> bool:
        """Whether this half hour was booked."""
        booking = self.bookings.get(key)
        if booking is None or not self.plan:
            return False
        index = int((now - self.plan.slots[0].start).total_seconds() // 1800)
        return index in booking.slots

    def minute(self, now: datetime, *, counts: bool) -> None:
        """One minute of life."""
        house, s = self.house, self.house.switches
        mine = (s.pool, s.hot_water, s.car_on, s.car_amps)
        habits(house, now, STEP_S)
        if self.things and counts:
            s.pool, s.hot_water, s.car_on, s.car_amps = mine
        if self.battery and counts:
            if now.minute % 30 == 0 or self.plan is None:
                self.think(now)
            self.control(now)
        hours = STEP_S / 3600
        house.step(now, STEP_S)
        base = house.load
        if self.things:
            base -= house.car + house.pool + house.water
        self.hours[now.hour] = self.hours.get(now.hour, 0.0) + base * hours
        self.temps[now.hour] = house.outdoor
        if (now.hour, now.minute) == (23, 59):
            self.learned.learn_day(self.hours, self.temps, now.weekday() >= 5)
            self.hours, self.temps = {}, {}
            for load in self.loads.values():
                load.new_day()
        if counts:
            self.count(now, hours)

    def count(self, now: datetime, hours: float) -> None:
        """Keep the score."""
        house, score = self.house, self.score
        bought, sold = max(house.grid, 0) * hours, max(-house.grid, 0) * hours
        score.cost += bought * self.prices.import_rate(now)
        score.cost -= sold * self.prices.export_price(now)
        score.bought += bought
        score.sold += sold
        score.car += house.car * hours
        score.pool_hours += hours if house.pool else 0
        score.water += house.water * hours
        if (now.hour, now.minute) == (7, 0):
            score.lowest_car = min(score.lowest_car, house.car_soc)


RACERS = [
    # name, HECS runs the battery, HECS runs the car and the loads
    ("Timers, battery on its own", False, False),
    ("HECS runs the battery", True, False),
    ("HECS runs everything", True, True),
]


def run(racer: tuple[str, bool, bool], start: datetime, days: int) -> Score:
    """Four weeks to learn, then the days that count."""
    name, battery, things = racer
    one = Racer(name, battery=battery, things=things)
    for step in range(-28 * 1440, days * 1440):
        one.minute(start + timedelta(minutes=step), counts=step >= 0)
    # Energy still in the batteries at the end is worth something.
    left = (one.house.soc * 13.5 + one.house.car_soc * 60) / 100
    one.score.cost -= left * 0.19
    return one.score


def left_undone(timers: Score, everything: Score) -> list[str]:
    """What the third house did not get that the timers gave the first.

    A cheap month proves nothing if the work was not done (dev/README.md, "Race a
    month in a few minutes": the same car energy and pool hours in all three). The
    car and the pool pump get a tenth of slack, as a run can end with the car a
    day's driving short. The tank only gets half: it holds 5 kWh and loses 6 a day,
    so what heating it takes depends on the time of day it is heated.
    """
    shares = (("car", "car", 0.9), ("pool pump", "pool_hours", 0.9))
    return [
        name
        for name, key, share in (*shares, ("hot water", "water", 0.5))
        if getattr(everything, key) < getattr(timers, key) * share
    ]


def main() -> int:
    """Run the race and print the table."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", type=int, default=1, choices=range(1, 13))
    parser.add_argument("--days", type=int, default=28)
    args = parser.parse_args()
    start = datetime(2026, args.month, 1, tzinfo=ZONE)
    with ProcessPoolExecutor() as pool:
        scores = list(pool.map(run, RACERS, repeat(start), repeat(args.days)))
    print(
        f"{args.days} days from {start:%d %B}, without the daily charge\n\n"
        f"{'':28}{'cost':>8}{'bought':>9}{'sold':>7}{'car':>7}{'pool':>7}{'car at 7':>10}"
    )
    first = scores[0].cost
    for (name, _, _), x in zip(RACERS, scores, strict=True):
        print(
            f"{name:28}{x.cost:8.2f}{x.bought:9.0f}{x.sold:7.0f}{x.car:7.0f}"
            f"{x.pool_hours:6.0f}h{x.lowest_car:9.0f}%   {x.cost - first:+.2f}"
        )
    if short := left_undone(scores[0], scores[2]):
        print(f"HECS ran everything, but came up short on: {', '.join(short)}")
        return 1
    # In summer a battery on its own is already close to perfect, so a tie is fine.
    return 0 if scores[1].cost < first * 1.01 and scores[2].cost < first * 0.8 else 1


if __name__ == "__main__":
    sys.exit(main())
