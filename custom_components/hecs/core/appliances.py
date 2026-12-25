# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Finds appliance runs from a power sensor and works out what each one cost."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import inf, isnan, nan
from typing import Any

from .ewma import Ewma, saved_number

GAP_S = 300.0  # a longer time without a reading leaves energy out


@dataclass(frozen=True)
class Run:
    """One finished run."""

    start: float
    end: float
    kwh: float
    cost: float
    partly: bool = False  # HECS may have missed a part, so it can have used more


@dataclass
class ApplianceTracker:
    """Watches one plug. A run ends after the power stays low for a while."""

    start_w: float = 10.0
    quiet_s: float = 300.0
    running_since: float | None = None
    quiet_since: float | None = None
    kwh: float = 0.0
    cost: float = 0.0
    last: tuple[float, float, float] | None = None
    seen: float | None = None  # the last time with a reading
    unseen_s: float = 0.0  # the part of this run that nobody saw
    cut: bool = False  # a run may have begun unseen, and may only be pausing now
    runs: int = 0
    last_run: Run | None = None
    typical_kwh: Ewma = field(default_factory=lambda: Ewma(alpha=0.2, low=0.0, high=50))
    typical_s: Ewma = field(
        default_factory=lambda: Ewma(alpha=0.2, low=0.0, high=86400)
    )

    def update(self, ts: float, watts: float | None, price: float) -> Run | None:
        """Feed one reading. Returns the run when one has just finished.

        price is what a kWh costs the house at this moment: the grid price while
        importing, the missed feed-in price while exporting.
        """
        previous, self.last = self.last, None if watts is None else (ts, watts, price)
        if watts is None:
            return None
        silent_s = inf if self.seen is None else max(ts - self.seen, 0.0)
        self.seen = ts
        if self.running_since is None:
            if watts >= self.start_w:
                self.running_since, self.quiet_since = ts, None
                self.kwh = self.cost = 0.0
                # After a long silence the run can have begun much earlier.
                whole = silent_s <= GAP_S and not self.cut
                self.unseen_s, self.cut = 0.0 if whole else inf, False
            elif self.cut or GAP_S < silent_s < inf:
                # Quiet for as long as ends a run shows that no run is going on.
                if self.quiet_since is None or silent_s > GAP_S:
                    self.quiet_since = ts
                self.cut = ts - self.quiet_since < self.quiet_s
            return None
        if previous is not None and 0 < ts - previous[0] <= GAP_S:
            kwh = (watts + previous[1]) / 2 * (ts - previous[0]) / 3_600_000
            self.kwh += kwh
            self.cost += kwh * previous[2]
        else:
            self.unseen_s += silent_s
        if watts >= self.start_w:
            self.quiet_since = None
            return None
        if self.quiet_since is None:
            self.quiet_since = ts
        if ts - self.quiet_since < self.quiet_s:
            return None
        partly = self.unseen_s > GAP_S
        run = Run(self.running_since, self.quiet_since, self.kwh, self.cost, partly)
        self.running_since = self.quiet_since = None
        if run.kwh < 0.02:
            return None
        self.runs += 1
        self.last_run = run
        if not partly:  # part of a run is not what a run uses
            self.typical_kwh.update(run.kwh)
            self.typical_s.update(run.end - run.start)
        return run

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        last = self.last_run
        return {
            "runs": self.runs,
            "last": [last.start, last.end, last.kwh, last.cost] if last else None,
            "partly": bool(last and last.partly),
            "typical_kwh": self.typical_kwh.dump(),
            "typical_s": self.typical_s.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        self.cut = True
        self.runs = max(int(saved_number(data.get("runs"), 0)), 0)
        last = data.get("last")
        if isinstance(last, list) and len(last) == 4:
            values = [saved_number(v, nan) for v in last]
            if not any(isnan(v) for v in values):
                start, end, kwh, cost = values
                partly = data.get("partly") is True
                self.last_run = Run(start, end, kwh, cost, partly)
        self.typical_kwh.load(data.get("typical_kwh"))
        self.typical_s.load(data.get("typical_s"))
