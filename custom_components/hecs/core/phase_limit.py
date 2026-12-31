# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""One more upper bound on a car's charge current: what each phase has room for.

This is not a safety device. The breaker is. It only says how many amps a car may
have; the car controller still decides, and sends every order.

The target is the limit the owner typed, less the margin. Above it for a while, the
cars are lowered. The wait is shorter the further above it: short peaks, such as a
kettle that boils for some minutes, pass without a change. The way back is slow and
needs spare room, so a car does not swing up and down. The times are a choice about
comfort. They follow no standard and say nothing about what the wiring can take.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import floor

BIG = 1.25  # above the target by more than a quarter: act at once
HIGH = 1.10
HIGH_S = 300.0  # above HIGH for this long. A full kettle takes about four minutes
OVER_S = 420.0  # above the target at all for this long
SETTLE_S = 30.0  # a reading must be this much newer than a cut to count again
BLIND_S = 60.0  # a short break in the readings changes nothing
QUIET_S = 300.0  # spare room for this long before the first step back up
STEP_S = 60.0  # and this long before each next one
STEP_A = 2
ROOM_A = 2.0  # spare amps wanted beyond a step, so it does not swing


@dataclass(frozen=True)
class Reading:
    """A fresh current on one phase, and when the meter reported it."""

    amps: float
    at: float


@dataclass(frozen=True)
class Charger:
    """A car that HECS may lower, as it is now.

    now is the current HECS has it set to, 0 when it is not charging. draw is what
    its meter shows as amps on each phase it uses, None when that is not known. A
    charger that only switches on and off has the same lowest and highest current.
    """

    key: str
    phases: tuple[int, ...]
    min_amps: int
    max_amps: int
    now: int = 0
    draw: float | None = None

    @property
    def base(self) -> float:
        """The amps of this car that the phase readings already hold."""
        return self.now if self.draw is None else min(float(self.now), self.draw)


@dataclass
class _Held:
    amps: int  # no more than this, 0 is paused
    room_since: float | None = None
    stepped: bool = False


@dataclass
class PhaseLimit:
    """Room per phase. Call update once per tick, then bound and took for each car."""

    limit_a: float
    margin_a: float
    ts: float = 0.0
    over_since: dict[int, float] = field(default_factory=dict)
    high_since: dict[int, float] = field(default_factory=dict)
    cut_at: dict[int, float] = field(default_factory=dict)
    blind_since: dict[int, float] = field(default_factory=dict)
    held: dict[str, _Held] = field(default_factory=dict)
    cars: dict[str, Charger] = field(default_factory=dict)
    room: dict[int, float] = field(default_factory=dict)

    @property
    def target(self) -> float:
        """The current that each phase should stay within."""
        return max(self.limit_a - self.margin_a, 0.0)

    def forget(self, key: str) -> None:
        """The car is unplugged or away, so its next charge starts clean."""
        self.held.pop(key, None)

    def held_amps(self, key: str) -> int | None:
        """The most this car may have after a cut or a blind spell."""
        held = self.held.get(key)
        return None if held is None else held.amps

    def _due(self, phase: int, reading: Reading) -> bool:
        """Whether this phase has been too high for long enough to act on."""
        target = self.target
        if reading.amps <= target:
            self.over_since.pop(phase, None)
            self.high_since.pop(phase, None)
            return False
        over = self.ts - self.over_since.setdefault(phase, self.ts)
        high = 0.0
        if reading.amps > target * HIGH:
            high = self.ts - self.high_since.setdefault(phase, self.ts)
        else:
            self.high_since.pop(phase, None)
        # A report from before the last cut still shows the old current.
        if reading.at < self.cut_at.get(phase, float("-inf")) + SETTLE_S:
            return False
        return reading.amps > target * BIG or high >= HIGH_S or over >= OVER_S

    def update(
        self,
        ts: float,
        readings: Mapping[int, Reading | None],
        cars: Sequence[Charger],
    ) -> None:
        """Take one tick. cars are in the order of who comes first."""
        self.ts = ts
        self.cars = {car.key: car for car in cars}
        self.room, excess = {}, {}
        for phase in (1, 2, 3):
            reading = readings.get(phase)
            if reading is None:
                self.blind_since.setdefault(phase, ts)
                self.over_since.pop(phase, None)
                self.high_since.pop(phase, None)
                continue
            self.blind_since.pop(phase, None)
            self.room[phase] = self.target - reading.amps
            if self._due(phase, reading):
                excess[phase] = reading.amps - self.target
        cut = self._cut(excess)
        self._blind(cars)
        self._return(cars, cut)

    def _cut(self, excess: dict[int, float]) -> set[str]:
        """Lower cars, the last in line first, until the excess is gone."""
        cut: set[str] = set()
        for car in reversed(list(self.cars.values())):
            need = max((excess.get(p, 0.0) for p in car.phases), default=0.0)
            if car.now <= 0 or need <= 0:
                continue
            # A car that has not begun to draw is in no reading yet.
            drawing = car.draw is None or car.draw > 0
            base = car.base if drawing else float(car.now)
            amps = min(floor(base - need + 1e-6), car.now - 1)
            if amps < car.min_amps:
                amps = 0
            held = self.held.get(car.key)
            self.held[car.key] = _Held(amps if held is None else min(amps, held.amps))
            cut.add(car.key)
            for phase in car.phases:
                if phase in excess:
                    excess[phase] -= base - amps if drawing else 0.0
                    self.cut_at[phase] = self.ts
        return cut

    def _lost(self, car: Charger) -> list[int]:
        """The phases of this car without a usable reading."""
        return [p for p in car.phases if p not in self.room]

    def _long_blind(self, car: Charger) -> bool:
        return any(self.ts - self.blind_since[p] >= BLIND_S for p in self._lost(car))

    def _blind(self, cars: Sequence[Charger]) -> None:
        """Without readings HECS does not guess: the lowest current, no more."""
        for car in cars:
            if self._long_blind(car):
                # A car that was paused stays paused.
                amps = self.held_amps(car.key)
                amps = car.min_amps if amps is None else min(amps, car.min_amps)
                self.held[car.key] = _Held(amps)

    def _return(self, cars: Sequence[Charger], cut: set[str]) -> None:
        """Let held cars go up again, one small step at a time."""
        room = dict(self.room)
        for car in cars:
            held = self.held.get(car.key)
            if held is None or car.key in cut or self._lost(car):
                continue
            amps = (
                car.min_amps
                if held.amps < car.min_amps
                else min(held.amps + STEP_A, car.max_amps)
            )
            need = amps - car.base
            if min(room[p] for p in car.phases) < need + ROOM_A:
                held.room_since = None
                continue
            if held.room_since is None:
                held.room_since = self.ts
            if self.ts - held.room_since < (STEP_S if held.stepped else QUIET_S):
                continue
            held.amps, held.stepped, held.room_since = amps, True, self.ts
            for phase in car.phases:
                room[phase] -= max(need, 0.0)
            if amps >= car.max_amps:
                del self.held[car.key]

    def bound(self, key: str) -> int | None:
        """The most amps this car may be given now. None: no bound from the phases."""
        car = self.cars.get(key)
        if car is None:
            return None
        if self._lost(car):
            free = car.now
            if self._long_blind(car):
                # A charger that only switches on and off is not started blind.
                adjustable = car.min_amps < car.max_amps
                free = car.min_amps if car.now or adjustable else 0
        else:
            # Never more than there is room for. Less only by way of a cut.
            free = max(floor(car.base + min(self.room[p] for p in car.phases)), car.now)
        held = self.held.get(key)
        if held is not None:
            free = min(free, held.amps)
        return None if free >= car.max_amps else max(free, 0)

    def took(self, key: str, amps: int) -> None:
        """Count what was ordered for a car, so the next car cannot have it too."""
        car = self.cars.get(key)
        if car is None:
            return
        more = max(amps - car.base, 0.0)
        for phase in car.phases:
            if phase in self.room:
                self.room[phase] -= more
