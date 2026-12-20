# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Keep bad readings out of what HECS learns.

Meters glitch: one reading of 60 kW from a 5 kW house, a battery level that
drops to 0 for one read, a sensor that stopped reporting an hour ago but still
shows its last number. Three small, independent helpers catch each of these.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import isfinite
from statistics import median

# Below this many kept readings there is no picture of normal yet.
MIN_KEPT = 5
# Turns the median absolute deviation into a standard-deviation-like scale.
Z_SCALE = 0.6745
# A real change shows up again and again; the third refusal in a row lets it in.
REJECTS_TO_ACCEPT = 3
# After this long with no good level, nothing is left to compare a new one with.
LONG_GAP_S = 3600.0


@dataclass
class SpikeFilter:
    """Refuses one-off power spikes but lets a real change through."""

    size: int = 15  # readings kept
    max_z: float = 6.0
    max_step: float = 0.0  # a rise up to this is always fine (kW); 0 = no such rule
    floor: float = 0.05  # the spread never counts as smaller than this (kW)
    _kept: deque[float] = field(default_factory=deque, repr=False)
    _last: float | None = field(default=None, repr=False)
    _run: int = field(default=0, repr=False)
    _rejected: int = field(default=0, repr=False)

    @property
    def rejected(self) -> int:
        """How many readings have been refused in total."""
        return self._rejected

    def accept(self, value: float) -> bool:
        """Whether a reading is fit to learn from. Kept readings shape the next call."""
        if not isfinite(value) or value < 0:
            self._rejected += 1
            return False
        if self._fits(value):
            self._keep(value)
            return True
        self._run += 1
        if self._run >= REJECTS_TO_ACCEPT:
            self._keep(value)
            return True
        self._rejected += 1
        return False

    def _fits(self, value: float) -> bool:
        if len(self._kept) < MIN_KEPT:
            return True
        middle = median(self._kept)
        if value <= middle:
            return True
        last = self._last
        if self.max_step > 0 and last is not None and value - last <= self.max_step:
            return True
        spread = max(median(abs(x - middle) for x in self._kept), self.floor)
        return Z_SCALE * (value - middle) / spread <= self.max_z

    def _keep(self, value: float) -> None:
        self._kept.append(value)
        while len(self._kept) > max(self.size, 1):
            self._kept.popleft()
        self._last, self._run = value, 0


@dataclass
class JumpGuard:
    """Holds a battery or car level steady through an unbelievable jump."""

    max_jump: float = 15.0  # points between two reads that is believable
    hold_s: float = 300.0
    _good: float | None = field(default=None, repr=False)
    _good_ts: float = field(default=float("-inf"), repr=False)
    _doubt: float | None = field(default=None, repr=False)
    _doubt_ts: float = field(default=float("-inf"), repr=False)

    @property
    def doubted(self) -> bool:
        """Whether a new level is being watched before it is believed."""
        return self._doubt is not None

    def read(self, ts: float, value: float | None) -> float | None:
        """The level to use, in percent, or None when there is none worth using."""
        if value is None or not isfinite(value) or not 0 <= value <= 100:
            return self._last_good(ts)
        if self._good is None or ts - self._good_ts > LONG_GAP_S:
            return self._believe(ts, value)
        if abs(value - self._good) <= self.max_jump:
            return self._believe(ts, value)
        if self._doubt is None or abs(value - self._doubt) > self.max_jump:
            self._doubt, self._doubt_ts = value, ts
            return self._good
        if ts - self._doubt_ts >= self.hold_s:
            return self._believe(ts, value)
        return self._good

    def _last_good(self, ts: float) -> float | None:
        if self._good is not None and ts - self._good_ts < self.hold_s:
            return self._good
        return None

    def _believe(self, ts: float, value: float) -> float:
        self._good, self._good_ts = value, ts
        self._doubt, self._doubt_ts = None, float("-inf")
        return value


@dataclass
class Stale:
    """Names readings whose source has stopped reporting."""

    limit_s: float = 900.0
    _old: frozenset[str] = field(default_factory=frozenset, repr=False)

    def check(self, ts: float, reported: Mapping[str, float | None]) -> tuple[str, ...]:
        """Names older than the limit on this check and the one before, sorted."""
        old = frozenset(
            name
            for name, when in reported.items()
            if when is not None and isfinite(when) and ts - when > self.limit_s
        )
        both = old & self._old
        self._old = old
        return tuple(sorted(both))
