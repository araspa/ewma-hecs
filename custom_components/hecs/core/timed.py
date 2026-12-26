# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Charge now with an end: a length of time, or an amount of energy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ewma import saved_number
from .session import MAX_GAP_S

OFF = "off"
OTHER = "other"  # an amount set by the action that the list does not have
HOURS = {"1h": 1.0, "2h": 2.0, "3h": 3.0, "4h": 4.0, "6h": 6.0}
KWH = {"10kwh": 10.0, "20kwh": 20.0, "30kwh": 30.0, "40kwh": 40.0}
MIN_HOURS, MAX_HOURS = 0.25, 24.0
MIN_KWH, MAX_KWH = 1.0, 200.0
# Told to charge and taking nothing for this long, the car has had all it wants.
FULL_S = 600.0


@dataclass
class Ask:
    """One timed or counted charge. Exactly one of `hours` and `kwh` is set."""

    hours: float | None = None
    kwh: float | None = None
    until: float | None = None  # epoch seconds, so a clock change moves nothing
    added_kwh: float = 0.0
    last: tuple[float, float] | None = None  # the last known power, not saved
    idle_since: float | None = None

    @classmethod
    def new(cls, ts: float, hours: float | None, kwh: float | None) -> Ask:
        """Start counting from now."""
        if hours is not None:
            return cls(hours=hours, until=ts + hours * 3600)
        return cls(kwh=kwh)

    @property
    def choice(self) -> str:
        """The option of the list that stands for this."""
        options, amount = (
            (HOURS, self.hours) if self.hours is not None else (KWH, self.kwh)
        )
        return next((k for k, v in options.items() if v == amount), OTHER)

    @property
    def left_kwh(self) -> float:
        """Energy still to put in."""
        return max((self.kwh or 0.0) - self.added_kwh, 0.0)

    def add(self, ts: float, kw: float | None) -> None:
        """Count measured power. A time nobody measured adds nothing."""
        if kw is None:
            self.last = None
            return
        if self.last and 0 < ts - self.last[0] <= MAX_GAP_S:
            self.added_kwh += (self.last[1] + kw) / 2 * (ts - self.last[0]) / 3600
        self.last = ts, kw

    def full(self, ts: float, idle: bool) -> bool:
        """Whether the car has refused power for so long that it has enough."""
        if not idle:
            self.idle_since = None
            return False
        if self.idle_since is None:
            self.idle_since = ts
        return ts - self.idle_since >= FULL_S

    def done(self, ts: float) -> bool:
        """Whether the time is up, or the energy is in."""
        if self.until is not None:
            return ts >= self.until
        return self.left_kwh <= 1e-6

    def dump(self) -> dict[str, float | None]:
        """Compact form for storage."""
        return {
            "hours": self.hours,
            "kwh": self.kwh,
            "until": self.until,
            "added": self.added_kwh,
        }

    @classmethod
    def restore(cls, data: Any, ts: float) -> Ask | None:
        """Rebuild from storage; None when anything is damaged."""
        if not isinstance(data, dict):
            return None
        hours, kwh = data.get("hours"), data.get("kwh")
        nan = float("nan")
        if hours is not None and kwh is None:
            hours = saved_number(hours, nan)
            until = saved_number(data.get("until"), nan)
            # A far future end would keep a car charging for days.
            if MIN_HOURS <= hours <= MAX_HOURS and until - ts <= MAX_HOURS * 3600:
                return cls(hours=hours, until=until)
        elif kwh is not None and hours is None:
            kwh = saved_number(kwh, nan)
            added = saved_number(data.get("added"), nan)
            if MIN_KWH <= kwh <= MAX_KWH and 0 <= added <= MAX_KWH:
                return cls(kwh=kwh, added_kwh=added)
        return None
