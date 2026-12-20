# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How careful to be with the solar forecast, learned from real days.

A solar forecast gives a middle figure and a poor-day figure. Planning on the
middle runs the battery flat on the days the sun falls short; planning on the
poor figure buys power that was not needed. This learner moves one blend between
the two so that the figure it plans on is beaten on about four days in five.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number

# Outcomes kept for the recent hit rate: about a month of days.
KEEP_DAYS = 30
# Fewer counted days than this say nothing yet about the recent hit rate.
MIN_DAYS = 7


@dataclass
class Caution:
    """A single blend between the middle and the poor solar forecast."""

    target: float = 0.2  # share of days allowed to fall short
    rate: float = 0.05
    blend: float = 0.5  # 0 = plan on the middle, 1 = plan on the poor figure
    days: int = 0
    short: int = 0
    recent: list[bool] = field(default_factory=list)

    def plan_on(self, poor: float | None, middle: float | None) -> float | None:
        """The solar figure to plan on, or None when either figure is unknown."""
        if poor is None or middle is None or not isfinite(poor + middle):
            return None
        return self.blend * poor + (1 - self.blend) * middle

    def day(
        self, planned: float | None, actual: float | None, *, clipped: bool = False
    ) -> float:
        """Learn from one finished day. Returns the new blend.

        A clipped day hid the true sun, so it is not counted. Nor is a day with
        nothing planned or an unknown figure.
        """
        if clipped or planned is None or actual is None:
            return self.blend
        if not isfinite(planned + actual) or planned <= 0:
            return self.blend
        miss = actual < planned
        self.blend = clamp(self.blend + self.rate * (miss - self.target), 0.0, 1.0)
        self.days += 1
        self.short += miss
        self.recent = [*self.recent, miss][-KEEP_DAYS:]
        return self.blend

    @property
    def hit_rate(self) -> float | None:
        """Share of the last 30 counted days that fell short; None under 7."""
        if len(self.recent) < MIN_DAYS:
            return None
        return sum(self.recent) / len(self.recent)

    def dump(self) -> dict[str, Any]:
        """State worth keeping across restarts."""
        return {
            "blend": self.blend,
            "days": self.days,
            "short": self.short,
            "recent": list(self.recent),
        }

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        self.blend = clamp(saved_number(data.get("blend"), self.blend), 0.0, 1.0)
        self.days = max(int(saved_number(data.get("days"), 0)), 0)
        self.short = int(clamp(saved_number(data.get("short"), 0), 0, self.days))
        recent = data.get("recent")
        if isinstance(recent, list):
            self.recent = [x for x in recent if isinstance(x, bool)][-KEEP_DAYS:]
