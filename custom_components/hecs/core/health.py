# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Self-checks: dead panels, flipped signs and sums that do not add up."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from .ewma import Ewma, clamp
from .ledger import HourRow
from .load import LEAST_HOURS

DEAD_KW = 0.02
OTHERS_KW = 1.0
DEAD_AFTER_S = 5400.0
LIT_KW = 0.5  # all strings together: this is daylight, not dawn or dusk
MISSED_SHARE = 0.1


@dataclass
class StringWatch:
    """Compares strings of panels with each other.

    Only counts minutes when the inverter is making all it can. A full battery or an
    export limit throttles strings unevenly, which looks exactly like a fault.

    Strings that face different ways make their power at different times of the day,
    so the shares of a day mean something only when nearly all of it was counted.
    """

    dead_since: dict[str, float] = field(default_factory=dict)
    share: dict[str, Ewma] = field(default_factory=dict)
    today: dict[str, float] = field(default_factory=dict)
    last_ts: float | None = None
    lit: bool = False
    seen_s: float = 0.0
    missed_s: float = 0.0

    def update(
        self, ts: float, strings: Mapping[str, float | None], counted: bool
    ) -> list[str]:
        """Feed one reading in kW. Returns the names of strings that look dead."""
        previous, self.last_ts = self.last_ts, ts
        known = {name: kw for name, kw in strings.items() if kw is not None}
        fair = counted and 2 <= len(known) == len(strings)
        self._cover(previous, ts, known, counted, fair)
        if not counted or len(known) < 2:
            self.dead_since.clear()
            return []
        if fair and previous is not None and 0 < ts - previous <= 180:
            for name, kw in known.items():
                self.today[name] = (
                    self.today.get(name, 0.0) + kw * (ts - previous) / 3600
                )
        dead = []
        for name, kw in known.items():
            best = max(v for n, v in known.items() if n != name)
            if kw < DEAD_KW and best >= OTHERS_KW:
                if ts - self.dead_since.setdefault(name, ts) >= DEAD_AFTER_S:
                    dead.append(name)
            else:
                self.dead_since.pop(name, None)
        return dead

    def _cover(
        self,
        previous: float | None,
        ts: float,
        known: Mapping[str, float],
        counted: bool,
        fair: bool,
    ) -> None:
        """Add up how much of the daylight was counted and how much was missed."""
        was_lit = self.lit
        if known:
            # Power is held back only while there is sun, however little is left.
            self.lit = not counted or sum(known.values()) >= LIT_KW
        elif not was_lit:
            self.last_ts = previous  # judge this gap when the power is known again
            return
        if previous is None:
            if self.lit:  # nobody saw the start of the day
                self.missed_s = 86400.0
        elif fair and ts - previous <= 180:
            if self.lit:
                self.seen_s += max(ts - previous, 0.0)
        elif self.lit or was_lit:
            self.missed_s += max(ts - previous, 0.0)

    def end_day(self) -> list[tuple[str, float]]:
        """Close the day. Returns strings well below their usual share.

        A day with too much of its daylight missing is neither judged nor learned.
        """
        total = sum(self.today.values())
        weak = []
        whole = self.missed_s <= MISSED_SHARE * self.seen_s
        if whole and total >= 3 and len(self.today) >= 2:
            for name, kwh in self.today.items():
                learner = self.share.setdefault(name, _share())
                now = kwh / total
                usual = learner.get(now)
                if learner.n >= 10 and now < usual * 0.75:
                    weak.append((name, 1 - now / usual))
                else:  # a weak day must not become the new normal
                    learner.update(now)
        self.today.clear()
        self.lit, self.seen_s, self.missed_s = False, 0.0, 0.0
        return weak

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {name: learner.dump() for name, learner in self.share.items()}

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if isinstance(data, dict):
            for name, value in data.items():
                self.share[name] = _share()
                self.share[name].load(value)


def _share() -> Ewma:
    return Ewma(alpha=0.05, low=0.0, high=1.0)


def balance_error(rows: Sequence[HourRow]) -> float | None:
    """Share of energy that does not add up. None when there is too little data.

    Everything that comes in (solar, grid, battery) has to equal everything that
    goes out. A wrong sensor or a flipped sign shows up here first.
    """
    good = [r for r in rows if r.complete]
    if len(good) < 12:
        return None
    came_in = sum(r.pv + r.grid_in + r.batt_out for r in good)
    went_out = sum(r.load + r.grid_out + r.batt_in for r in good)
    biggest = max(came_in, went_out)
    if biggest < 2:
        return None
    return abs(came_in - went_out) / biggest


def battery_sign_ok(rows: Sequence[HourRow], capacity: float) -> bool | None:
    """Whether charge and discharge move the SoC the right way. None if unsure."""
    agree = disagree = 0
    for before, after in pairwise(rows):
        if after.ts - before.ts != 3600 or before.soc is None or after.soc is None:
            continue
        moved = (after.soc - before.soc) / 100 * capacity
        power = after.batt_in - after.batt_out
        if abs(moved) < 0.3 or abs(power) < 0.3:
            continue
        if moved * power > 0:
            agree += 1
        else:
            disagree += 1
    if agree + disagree < 4:
        return None
    return agree >= disagree


def trust(days: int, solar_error: float | None, load_error: float | None) -> int:
    """0 to 100: how much the forecasts have earned."""
    learned = clamp(days / 21, 0.0, 1.0)
    errors = [e for e in (solar_error, load_error) if e is not None]
    if not errors:
        return round(20 * learned)
    accuracy = clamp(1 - sum(errors) / len(errors), 0.0, 1.0)
    return round(100 * (0.3 * learned + 0.7 * accuracy * min(1.0, 0.4 + learned)))


DAY_HOURS = 20  # a day has to be measured in at least this many full hours


def why_not_learned(
    measured: int, known: int, unusual: bool, silent: Sequence[str] = ()
) -> str | None:
    """Why yesterday taught nothing about the house. None when it did.

    `measured` counts the full hours, `known` those in which the use of the house
    could be told apart from cars and switched loads.
    """
    if measured < DAY_HOURS:
        now = f". There is no reading now from: {', '.join(silent)}" if silent else ""
        return (
            f"Yesterday has {measured} fully measured hours and a day needs "
            f"{DAY_HOURS}{now}"
        )
    if unusual:
        return (
            "The house was set to Away or Guests for more than an hour yesterday, "
            "so the day says nothing about a normal one"
        )
    if known < LEAST_HOURS:
        return (
            f"In {measured - known} hours of yesterday a car or a switched load may "
            "have run without a power reading, so the use of the house is not known"
        )
    return None


LEARNING, READY, IN_CONTROL = "learning", "ready", "control"
WATCHING = "watching"  # monitoring mode: set to never control
STAGES = [LEARNING, READY, IN_CONTROL, WATCHING]
LEARN_DAYS = 7  # finished days the house model has seen, history included
WATCH_DAYS = 3  # days HECS has run here and shown its own plan


def days_to_go(days_learned: int, days_watched: float) -> int:
    """Whole days of learning mode that are still worth waiting for."""
    left = max(LEARN_DAYS - days_learned, WATCH_DAYS - days_watched, 0.0)
    return int(-(-left // 1))


def stage(
    *,
    control: bool,
    days_learned: int,
    days_watched: float,
    healthy: bool,
    watch_only: bool = False,
) -> str:
    """Learning, ready for control, or in control.

    Learning mode is HECS with control off: it measures, learns and shows what it
    would do, and changes nothing. It is ready when it knows a week of this house,
    has run here for a few days, and has nothing to complain about.
    Watching is monitoring mode, chosen in the settings: learning that never ends
    in control, because something else runs the house.
    """
    if watch_only:
        return WATCHING
    if control:
        return IN_CONTROL
    if healthy and days_to_go(days_learned, days_watched) == 0:
        return READY
    return LEARNING
