# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The test run: what HECS would have paid while something else ran the battery.

While HECS only watches, it still decides every few seconds what it would do. The
test run keeps those decisions for each hour, then plays them against the hour
that really happened: the real sun, the real use and the real prices. A battery
of its own, started each midnight at the real battery's level, follows them.

Unlike the replay, nothing is known ahead. The decisions are the ones made at the
time, with the forecast of the time, so a day the forecast got wrong counts
against HECS. That makes the test run a fair match for the day as really run.

Both sides are priced the same way from the same hours. At midnight the energy
each side left in its battery is counted at the cheapest price of the day, so a
battery left fuller is not mistaken for money wasted.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime
from math import isfinite, nan
from typing import Any

from .allowance import Tier, Used
from .battery import BatterySpec, one_way
from .ewma import clamp, saved_number
from .ledger import FULL_HOUR_S, HourRow
from .planner import CHARGE, EXPORT, HOLD, SELF_USE, Limits, Slot, step

ACTIONS = (SELF_USE, HOLD, CHARGE, EXPORT)
KEEP_DAYS = 60
COMPARISON_VERSION = 2  # requires contiguous hours and ordered decisions
# Only unbroken days count. Daylight saving can make a whole day shorter.
MIN_HOURS = 22
HOUR_S = 3600
# One gap between two decisions is never taken as more than this. Longer, and
# HECS was not deciding, so the time is not counted.
MAX_GAP_S = 600.0
TINY = 1e-9
PLACES = 4


@dataclass(frozen=True)
class ShadowDay:
    """One local day: what was paid, and what HECS would have paid."""

    day: str
    paid: float  # the day as really run, energy only
    hecs: float  # the same day with HECS's own decisions
    hours: int  # hours followed

    @property
    def saved(self) -> float:
        """Positive when HECS would have paid less."""
        return self.paid - self.hecs

    def dump(self) -> list[Any]:
        """Compact form for storage."""
        return [
            self.day,
            round(self.paid, PLACES),
            round(self.hecs, PLACES),
            self.hours,
        ]

    @classmethod
    def restore(cls, data: Any) -> ShadowDay | None:
        """Rebuild from storage; None when the record is damaged."""
        if not isinstance(data, list) or len(data) != 4 or not isinstance(data[0], str):
            return None
        try:
            date.fromisoformat(data[0])
        except ValueError:
            return None
        paid, hecs = saved_number(data[1], nan), saved_number(data[2], nan)
        if not isfinite(paid) or not isfinite(hecs):
            return None
        hours = data[3]
        if not isinstance(hours, int) or not MIN_HOURS <= hours <= 25:
            return None
        return cls(data[0], paid, hecs, hours)


@dataclass
class Shadow:
    """The test run's state between hours."""

    day: str | None = None
    energy: float | None = None  # kWh in the test run's battery
    paid: float = 0.0
    hecs: float = 0.0
    hours: int = 0
    cheapest: float | None = None  # lowest buying price of the day so far
    real_end: float | None = None  # kWh in the real battery at the last hour
    # This hour's decisions: action -> [seconds, kW x seconds]
    mix: dict[str, list[float]] = field(default_factory=dict)
    # Keep consecutive decisions in order too. Charging, selling and charging
    # again can leave a different level from doing all the charging first.
    _runs: list[tuple[str, float, float]] = field(default_factory=list)
    _next_ts: int | None = None
    _ended: bool = False
    _capacity: float | None = field(default=None, init=False)
    _round_trip: float | None = field(default=None, init=False)
    last_ts: float | None = None
    bought: Used = field(default_factory=Used)  # what HECS would have used today
    last_action: str = SELF_USE  # what HECS chose at last_ts
    last_kw: float = 0.0
    days: list[ShadowDay] = field(default_factory=list)
    legacy_days: list[ShadowDay] = field(default_factory=list)

    # ------------------------------------------------------------ decisions

    def decide(self, now: float, action: str, kw: float) -> None:
        """Note a decision and credit the time since the last one.

        The time goes to the action HECS chose last time, because that is what
        the battery would have been doing until now.
        """
        if action not in ACTIONS:
            action = SELF_USE
        last, before, before_kw = self.last_ts, self.last_action, self.last_kw
        self.last_ts, self.last_action, self.last_kw = now, action, max(kw, 0.0)
        if last is None:
            return
        gap = now - last
        if gap <= 0 or gap > MAX_GAP_S:
            return
        held = self.mix.setdefault(before, [0.0, 0.0])
        held[0] += gap
        held[1] += before_kw * gap
        if self._runs and self._runs[-1][:2] == (before, before_kw):
            gap += self._runs.pop()[2]
        self._runs.append((before, before_kw, gap))

    def pause(self) -> None:
        """HECS stopped deciding (it took control, or it is off). Break the day.

        A day that has ended only waits for the first hour of the next one, so it
        is closed here.
        """
        self._finish()
        self.mix.clear()
        self._runs.clear()
        self.last_ts = None
        self.day = None
        self._capacity = self._round_trip = None
        self.energy = None

    # ---------------------------------------------------------------- hours

    def hour(
        self,
        day: str,
        start: datetime,
        row: HourRow,
        buy: float,
        sell: float,
        start_soc: float | None,
        spec: BatterySpec,
        limits: Limits,
        tier: Tier | None = None,
    ) -> ShadowDay | None:
        """Play one finished hour. Returns a day when this hour began a new one."""
        finished = None
        if day != self.day:
            finished = self._finish()
            self._start(day, start_soc if start.hour == 0 else None, spec)
            self._next_ts = row.ts
        # The coordinator closes the meter hour before recording the new
        # decision. Split the last interval at the boundary, never count it twice.
        end = row.ts + HOUR_S
        if self.last_ts is not None and row.ts <= self.last_ts < end:
            self.decide(end, self.last_action, self.last_kw)
        runs, self._runs = self._runs, []
        self.mix.clear()
        total = sum(seconds for _, _, seconds in runs)
        if (
            self.energy is None
            or self._capacity is None
            or self._round_trip is None
            or row.ts != self._next_ts
            or not row.complete
            or not FULL_HOUR_S <= total <= HOUR_S + TINY
        ):
            # A missing hour, or only a few minutes of decisions, cannot be
            # replaced by a full hour of an order that might not have lasted.
            self.energy = None
            return finished
        self._next_ts = end
        self._ended = start.hour == 23
        # The same percentage must represent the same stored kWh all day.
        # Update live power limits and taper, but adopt a new calibration only
        # at tomorrow's observed opening level.
        spec = replace(spec, capacity=self._capacity, round_trip=self._round_trip)
        energy = self.energy
        cost = 0.0
        for action, kw, seconds in runs:
            part = seconds / total
            slot = Slot(start, part, row.pv * part, row.load * part, buy, sell)
            fraction = 0.0
            if action == CHARGE:
                # Apply the ordered kW to each taper band, then express the
                # resulting energy as a fraction of the whole interval's room.
                capped = replace(spec, max_charge=min(spec.max_charge, kw))
                room = spec.charge_room(energy, part)
                fraction = capped.charge_room(energy, part) / max(room, TINY)
            energy, grid_in, grid_out, _, _ = step(
                slot, 0.0, energy, action, fraction, spec, limits
            )
            cost += grid_in * buy - grid_out * sell
            cost += self.bought.charge(tier, grid_in)
        self.energy = energy
        self.hecs += cost
        if tier:  # the meter's money already has the limit in it
            self.paid += row.cost - row.grid_out * sell
            buy += max(tier.extra, 0.0)
        else:
            self.paid += row.grid_in * buy - row.grid_out * sell
        self.hours += 1
        self.cheapest = buy if self.cheapest is None else min(self.cheapest, buy)
        self.real_end = (
            None
            if row.soc is None
            else spec.capacity * clamp(row.soc, 0.0, 100.0) / 100
        )
        return finished

    def _start(self, day: str, start_soc: float | None, spec: BatterySpec) -> None:
        self.day = day
        self.paid = self.hecs = 0.0
        self.bought = Used()
        self.hours = 0
        self._ended = False
        self._capacity, self._round_trip = spec.capacity, spec.round_trip
        self.cheapest = self.real_end = None
        self.energy = (
            None
            if start_soc is None or spec.capacity <= 0
            else spec.capacity * clamp(start_soc, 0.0, 100.0) / 100
        )

    def _finish(self) -> ShadowDay | None:
        """Close the day that ends here, if enough of it was followed."""
        if self.day is None or self.hours < MIN_HOURS or not self._ended:
            return None
        if (
            self.energy is None
            or self.real_end is None
            or self.cheapest is None
            or self._round_trip is None
        ):
            return None
        # Energy left behind is worth what it would cost to buy back at the cheapest
        # price of the day, after the battery's own loss on the way in.
        worth = max(self.cheapest, 0.0) / one_way(self._round_trip)
        hecs = self.hecs - (self.energy - self.real_end) * worth
        done = ShadowDay(
            self.day, round(self.paid, PLACES), round(hecs, PLACES), self.hours
        )
        self.days = [d for d in self.days if d.day != done.day][-(KEEP_DAYS - 1) :]
        self.days.append(done)
        return done

    # -------------------------------------------------------------- storage

    def dump(self) -> dict[str, Any]:
        """Save prior comparisons separately until new days displace them."""
        return {
            "comparison_version": COMPARISON_VERSION,
            "ended": self._ended,
            "capacity": self._capacity,
            "round_trip": self._round_trip,
            "day": self.day,
            "energy": None if self.energy is None else round(self.energy, PLACES),
            "paid": round(self.paid, PLACES),
            "hecs": round(self.hecs, PLACES),
            "hours": self.hours,
            "cheapest": self.cheapest,
            "real_end": self.real_end,
            "days": [d.dump() for d in self.days],
            "legacy_days": [
                d.dump() for d in self.legacy_days[len(self.days) - KEEP_DAYS :]
            ]
            if len(self.days) < KEEP_DAYS
            else [],
        }

    @classmethod
    def restore(cls, data: Any) -> Shadow:
        """Rebuild from storage; a damaged record starts afresh, keeping good days."""
        shadow = cls()
        if not isinstance(data, dict):
            return shadow

        def read_days(key: str) -> list[ShadowDay]:
            values = data.get(key)
            if not isinstance(values, list):
                return []
            return [d for item in values if (d := ShadowDay.restore(item))][-KEEP_DAYS:]

        if data.get("comparison_version") != COMPARISON_VERSION:
            # Old daily totals lack the decision history needed to recalculate
            # them. Preserve them outside the tally and abandon any open day.
            shadow.legacy_days = read_days("days")
            return shadow
        shadow.days = read_days("days")
        shadow.legacy_days = read_days("legacy_days")

        def number(key: str) -> float | None:
            value = saved_number(data.get(key), nan)
            return value if isfinite(value) else None

        day, hours = data.get("day"), data.get("hours")
        paid, hecs = number("paid"), number("hecs")
        capacity, efficiency = number("capacity"), number("round_trip")
        if (
            data.get("ended") is True
            and capacity is not None
            and capacity > 0
            and efficiency is not None
            and 0.5 <= efficiency <= 1
            and isinstance(day, str)
            and isinstance(hours, int)
            and MIN_HOURS <= hours <= 25
            and paid is not None
            and hecs is not None
        ):
            # A full day can be waiting for the first closed hour of tomorrow.
            # Never resume a partial comparison across a restart.
            # Older pending days lack the model used to price their inventory.
            # Completed historical totals above remain valid.
            shadow._capacity, shadow._round_trip = capacity, efficiency
            shadow._ended = True
            shadow.day, shadow.hours = day, hours
            shadow.paid, shadow.hecs = paid, hecs
            shadow.energy = number("energy")
            shadow.cheapest = number("cheapest")
            shadow.real_end = number("real_end")
        return shadow


@dataclass(frozen=True)
class Tally:
    """The test run so far, for people."""

    days: int
    paid: float
    hecs: float
    hecs_cheaper: int  # days HECS would have paid less

    @property
    def saved(self) -> float:
        """Positive when HECS would have paid less."""
        return self.paid - self.hecs


def tally(days: list[ShadowDay]) -> Tally:
    """Totals over the days kept."""
    return Tally(
        days=len(days),
        paid=round(sum(d.paid for d in days), 2),
        hecs=round(sum(d.hecs for d in days), 2),
        hecs_cheaper=sum(1 for d in days if d.hecs < d.paid - 0.005),
    )
