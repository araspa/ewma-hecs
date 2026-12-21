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

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .battery import BatterySpec
from .ewma import clamp
from .ledger import HourRow
from .planner import CHARGE, EXPORT, HOLD, SELF_USE, Limits, Slot, step

ACTIONS = (SELF_USE, HOLD, CHARGE, EXPORT)
KEEP_DAYS = 60
# A day counts only when most of it was followed. A restart or a gap in the meters
# leaves a day out, never a guess in.
MIN_HOURS = 22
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
        paid, hecs, hours = data[1:]
        if any(
            isinstance(v, bool) or not isinstance(v, int | float) for v in (paid, hecs)
        ):
            return None
        if isinstance(hours, bool) or not isinstance(hours, int):
            return None
        return cls(data[0], float(paid), float(hecs), hours)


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
    last_ts: float | None = None
    last_action: str = SELF_USE  # what HECS chose at last_ts
    last_kw: float = 0.0
    days: list[ShadowDay] = field(default_factory=list)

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

    def pause(self) -> None:
        """HECS stopped deciding (it took control, or it is off). Break the day."""
        self.mix.clear()
        self.last_ts = None
        self.day = None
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
    ) -> ShadowDay | None:
        """Play one finished hour. Returns a day when this hour began a new one."""
        finished = None
        if day != self.day:
            finished = self._finish(spec)
            self._start(day, start_soc, spec)
        mix, self.mix = self.mix, {}
        if self.energy is None or not row.complete or not mix:
            # Not followed: no starting level, a broken hour, or no decisions.
            self.energy = None
            return finished
        total = sum(seconds for seconds, _ in mix.values())
        energy = self.energy
        cost = 0.0
        for action, (seconds, kw_s) in mix.items():
            part = seconds / total
            slot = Slot(start, part, row.pv * part, row.load * part, buy, sell)
            fraction = 0.0
            if action == CHARGE:
                kw = kw_s / max(seconds, TINY)
                rate = max(spec.charge_limit(energy), TINY)
                fraction = clamp(kw / rate, 0.0, 1.0)
            energy, grid_in, grid_out, _, _ = step(
                slot, 0.0, energy, action, fraction, spec, limits
            )
            cost += grid_in * buy - grid_out * sell
        self.energy = energy
        self.hecs += cost
        self.paid += row.grid_in * buy - row.grid_out * sell
        self.hours += 1
        self.cheapest = buy if self.cheapest is None else min(self.cheapest, buy)
        if row.soc is not None:
            self.real_end = spec.capacity * clamp(row.soc, 0.0, 100.0) / 100
        return finished

    def _start(self, day: str, start_soc: float | None, spec: BatterySpec) -> None:
        self.day = day
        self.paid = self.hecs = 0.0
        self.hours = 0
        self.cheapest = self.real_end = None
        self.energy = (
            None
            if start_soc is None or spec.capacity <= 0
            else spec.capacity * clamp(start_soc, 0.0, 100.0) / 100
        )

    def _finish(self, spec: BatterySpec) -> ShadowDay | None:
        """Close the day that ends here, if enough of it was followed."""
        if self.day is None or self.hours < MIN_HOURS:
            return None
        if self.energy is None or self.real_end is None or self.cheapest is None:
            return None
        # Energy left behind is worth what it would cost to buy back at the cheapest
        # price of the day, after the battery's own loss on the way in.
        worth = max(self.cheapest, 0.0) * spec.one_way
        hecs = self.hecs - (self.energy - self.real_end) * worth
        done = ShadowDay(
            self.day, round(self.paid, PLACES), round(hecs, PLACES), self.hours
        )
        self.days = [d for d in self.days if d.day != done.day][-(KEEP_DAYS - 1) :]
        self.days.append(done)
        return done

    # -------------------------------------------------------------- storage

    def dump(self) -> dict[str, Any]:
        """Kept between restarts. The hour under way is not: it restarts empty."""
        return {
            "day": self.day,
            "energy": None if self.energy is None else round(self.energy, PLACES),
            "paid": round(self.paid, PLACES),
            "hecs": round(self.hecs, PLACES),
            "hours": self.hours,
            "cheapest": self.cheapest,
            "real_end": self.real_end,
            "days": [d.dump() for d in self.days],
        }

    @classmethod
    def restore(cls, data: Any) -> Shadow:
        """Rebuild from storage; a damaged record starts afresh, keeping good days."""
        shadow = cls()
        if not isinstance(data, dict):
            return shadow
        days = data.get("days")
        shadow.days = [
            d
            for item in (days if isinstance(days, list) else [])
            if (d := ShadowDay.restore(item))
        ][-KEEP_DAYS:]

        def number(key: str) -> float | None:
            value = data.get(key)
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            return float(value)

        day, hours = data.get("day"), data.get("hours")
        paid, hecs = number("paid"), number("hecs")
        if (
            isinstance(day, str)
            and isinstance(hours, int)
            and not isinstance(hours, bool)
            and paid is not None
            and hecs is not None
        ):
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
