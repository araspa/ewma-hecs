# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How fast the battery really charges as it fills.

A battery takes less and less power near full. HECS learns that curve from its own
meters, so a plan does not count on power the battery will refuse, and the car does
not wait for a battery that has stopped taking the sun.

A sample is only believed when the battery was offered more than it took: it is
charging, nothing holds it back on purpose, and the house is selling power for a
whole minute without a break. Then what it took is its limit at that level.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .ewma import Ewma, clamp

BUCKET = 5.0  # percent of level per bucket; buckets 0-5, 5-10 ... 95-100
BUCKETS = 20  # 100% split into 5% buckets
SOLD_FOR_S = 60.0  # a minute of selling proves the battery had more on offer
MAX_GAP_S = 180.0  # a longer silence means the minute was not watched whole
MAX_JUMP = 3.0  # a bigger step in level in one call is a meter glitch
MIN_SAMPLES = 5  # one odd minute must not set a bucket
SLOWS_FROM = 70.0  # percent; from here up a battery only ever slows as it fills
MIN_IN = 0.2  # kW: less than this is standby noise, not charging
MAX_OUT = 0.05  # kW: any real discharge means the battery is not charging
MIN_SOLD = 0.15  # kW: real selling, above meter noise
POWER_FLOOR = 0.05  # kW: never divide by zero when the curve is empty
ALPHA = 0.2  # a bucket follows the battery as it ages, but not every minute
LOW_KW = 0.05  # a smaller limit is a broken reading
HIGH_KW = 50.0  # no home battery charges faster than this
MIN_EFFICIENCY = 0.5  # a worse figure is a typo, and would double the wait


def _number(value: float | None) -> float | None:
    """The reading as a number, or None when it is unknown or broken."""
    return value if value is not None and isfinite(value) else None


def _bucket(soc: float) -> int:
    return min(int(clamp(soc, 0.0, 100.0) // BUCKET), BUCKETS - 1)


def _new_buckets() -> list[Ewma]:
    return [Ewma(alpha=ALPHA, low=LOW_KW, high=HIGH_KW) for _ in range(BUCKETS)]


@dataclass
class TaperLearner:
    """Learns the most the battery will take at each level."""

    buckets: list[Ewma] = field(default_factory=_new_buckets)
    since: float | None = None
    last: float | None = None
    last_soc: float = 0.0
    total_in: float = 0.0
    total_soc: float = 0.0
    count: int = 0

    def update(
        self,
        ts: float,
        *,
        soc: float | None,
        battery_in: float | None,
        battery_out: float | None,
        grid_out: float | None,
        free: bool,
    ) -> None:
        """Watch one set of readings and learn when a full minute was seen."""
        level, taken = _number(soc), _number(battery_in)
        out, sold = _number(battery_out), _number(grid_out)
        if (
            not free
            or level is None
            or taken is None
            or out is None
            or sold is None
            or taken < MIN_IN
            or out > MAX_OUT
            or sold < MIN_SOLD
        ):
            self._reset()
            return
        self._watch(ts, clamp(level, 0.0, 100.0), taken)

    def _watch(self, ts: float, soc: float, battery_in: float) -> None:
        if (
            self.since is None
            or self.last is None
            or not 0 <= ts - self.last <= MAX_GAP_S
            or abs(soc - self.last_soc) > MAX_JUMP
        ):
            self._start(ts, soc, battery_in)
            return
        self.total_in += battery_in
        self.total_soc += soc
        self.count += 1
        self.last, self.last_soc = ts, soc
        if ts - self.since >= SOLD_FOR_S:
            average_soc = self.total_soc / self.count
            self.buckets[_bucket(average_soc)].update(self.total_in / self.count)
            self._reset()

    def _start(self, ts: float, soc: float, battery_in: float) -> None:
        self.since = self.last = ts
        self.last_soc = soc
        self.total_in, self.total_soc, self.count = battery_in, soc, 1

    def _reset(self) -> None:
        self.since = self.last = None
        self.total_in = self.total_soc = 0.0
        self.count = 0

    def _learned(self, index: int) -> float | None:
        bucket = self.buckets[index]
        if bucket.n < MIN_SAMPLES or bucket.value is None:
            return None
        return bucket.value

    def cap(self, soc: float | None) -> float | None:
        """The learned limit at this level in kW, or None while it is not known."""
        level = _number(soc)
        if level is None:
            return None
        index = _bucket(level)
        own = self._learned(index)
        if own is None:
            return None
        start = _bucket(SLOWS_FROM)
        lower = [v for i in range(start, index) if (v := self._learned(i)) is not None]
        return min([own, *lower])

    def curve(self, max_charge: float) -> tuple[float, ...]:
        """The most the battery takes in each 5% bucket.

        Near full the limit never rises with the level. Lower down each bucket
        stands alone, so a cold morning at 12% does not slow the plan at 50%.
        """
        start = _bucket(SLOWS_FROM)
        running = max_charge
        out: list[float] = []
        for index in range(BUCKETS):
            learned = self._learned(index)
            if index < start:
                out.append(max_charge if learned is None else min(max_charge, learned))
                continue
            if learned is not None:
                running = min(running, learned)
            out.append(running)
        return tuple(out)

    def hours_to_full(
        self,
        soc: float,
        capacity: float,
        max_charge: float,
        max_soc: float = 100.0,
        efficiency: float = 0.95,
    ) -> float:
        """Hours to reach max_soc when charging as fast as the curve allows."""
        if not (isfinite(soc) and isfinite(capacity) and isfinite(max_soc)):
            return 0.0
        start = clamp(soc, 0.0, 100.0)
        end = clamp(max_soc, 0.0, 100.0)
        if start >= end or capacity <= 0:
            return 0.0
        rate = clamp(efficiency, MIN_EFFICIENCY, 1.0) if isfinite(efficiency) else 1.0
        hours = 0.0
        for index, power in enumerate(self.curve(max_charge)):
            low = index * BUCKET
            span = min(low + BUCKET, end) - max(low, start)
            if span <= 0:
                continue
            kw = max(power, POWER_FLOOR) if isfinite(power) else POWER_FLOOR
            hours += capacity * span / 100 / (kw * rate)
        return hours

    @property
    def known(self) -> int:
        """How many buckets have enough samples to be trusted."""
        return sum(1 for i in range(BUCKETS) if self._learned(i) is not None)

    def dump(self) -> dict[str, Any]:
        """State worth keeping across restarts."""
        return {"buckets": [bucket.dump() for bucket in self.buckets]}

    def load(self, data: Any) -> None:
        """Restore the buckets, ignoring anything malformed."""
        self.buckets = _new_buckets()
        self._reset()
        if not isinstance(data, dict):
            return
        saved = data.get("buckets")
        if not isinstance(saved, list):
            return
        for bucket, item in zip(self.buckets, saved, strict=False):
            bucket.load(item if isinstance(item, dict) else None)
