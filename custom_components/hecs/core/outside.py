# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Notice when something else is steering the battery, and step aside.

An automation, the inverter's own schedule or the power company's app may also
drive the battery. Two controllers fight, and the house pays for it. So when the
battery plainly does something HECS did not ask for, HECS goes back to watching
for a day and says why. One press from the owner puts HECS back in charge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .ewma import saved_number
from .planner import HOLD, SELF_USE

SIGN_S = 600.0  # ten minutes of steady buying or selling is no passing cloud or kettle
GAP_S = 180.0  # readings further apart than this could hide a break
SIGN_KW = 1.0  # well above what the house alone moves through the battery and grid
LEVEL_MOVE = 0.5  # the level must agree, so a meter glitch cannot make a sign
GIVE_UPS = 3  # one ignored order can be a hiccup; three in a day is a pattern
GIVE_UP_WINDOW_S = 86400.0  # those three must fall within one day
ASIDE_S = 86400.0  # a day of watching, then HECS tries again
IGNORE_S = 7 * 86400.0  # after the owner says HECS is in charge, believe them a week
KEEP_GIVE_UPS = 10  # more than enough to count three; keeps the saved state small

# ASIDE_S in words, and the name of the button that ends it sooner.
TAIL = (
    "HECS is only watching for a day, then it tries again. "
    "Press Take control back to start sooner."
)
UNKNOWN = f"Something else was steering the battery, so {TAIL}"

_QUIET = (SELF_USE, HOLD)


@dataclass
class _Run:
    """One unbroken stretch of the battery doing something HECS did not ask for."""

    since: float | None = None
    soc: float = 0.0
    kw_sum: float = 0.0
    n: int = 0

    def clear(self) -> None:
        self.since, self.kw_sum, self.n = None, 0.0, 0

    def add(self, ts: float, kw: float, soc: float) -> None:
        if self.since is None:
            self.since, self.soc = ts, soc
        self.kw_sum += kw
        self.n += 1


@dataclass
class OutsideWatch:
    """Watches for another controller and keeps HECS out of a fight with it."""

    aside_until: float | None = None
    aside_reason: str | None = None
    ignore_until: float | None = None
    give_ups: list[tuple[float, str]] = field(default_factory=list)
    last_ts: float | None = None
    charging: _Run = field(default_factory=_Run)
    selling: _Run = field(default_factory=_Run)

    def update(
        self,
        ts: float,
        *,
        mode: str,
        in_control: bool,
        battery_in: float | None,
        battery_out: float | None,
        grid_in: float | None,
        grid_out: float | None,
        soc: float | None,
        pv: float | None = None,
    ) -> None:
        """Feed one reading. Counts only while HECS steers and asked for calm."""
        previous, self.last_ts = self.last_ts, ts
        # A time further off than this was saved while the clock was ahead.
        if self.aside_until is not None:
            self.aside_until = min(self.aside_until, ts + ASIDE_S)
        if self.ignore_until is not None:
            self.ignore_until = min(self.ignore_until, ts + IGNORE_S)
        if not in_control or mode not in _QUIET:
            self._clear()
            return
        if previous is not None and not 0 <= ts - previous <= GAP_S:
            self._clear()
        if self._ignoring(ts):
            return
        # Only what the battery takes beyond the panels can come from the grid:
        # a DC-coupled battery charges from the panels while the house buys.
        from_grid = None if battery_in is None else battery_in - max(pv or 0.0, 0.0)
        self._follow(self.charging, ts, from_grid, grid_in, soc, up=True)
        self._follow(self.selling, ts, battery_out, grid_out, soc, up=False)

    def _follow(
        self,
        run: _Run,
        ts: float,
        battery: float | None,
        grid: float | None,
        soc: float | None,
        *,
        up: bool,
    ) -> None:
        if battery is None or grid is None or soc is None:
            run.clear()
            return
        if battery <= SIGN_KW or grid <= SIGN_KW:
            run.clear()
            return
        run.add(ts, battery, soc)
        start = run.since if run.since is not None else ts
        if ts - start < SIGN_S:
            return
        moved = soc - run.soc if up else run.soc - soc
        if moved < LEVEL_MOVE:
            return
        kw = run.kw_sum / run.n
        minutes = round((ts - start) / 60)
        did = (
            "charged the battery from the grid" if up else "sold power from the battery"
        )
        run.clear()
        self._sign(
            ts, f"Something else {did} at {kw:.1f} kW for {minutes} minutes, so {TAIL}"
        )

    def gave_up(self, ts: float, what: str) -> None:
        """The battery ignored an order five times in a row. Three in a day is a sign."""
        if self._ignoring(ts):
            return
        recent = [g for g in self.give_ups if 0 <= ts - g[0] <= GIVE_UP_WINDOW_S]
        self.give_ups = [*recent, (ts, what)][-KEEP_GIVE_UPS:]
        if len(self.give_ups) < GIVE_UPS:
            return
        last = what.strip().rstrip(".")
        self.give_ups = []
        self._sign(
            ts,
            f"The battery did not follow HECS {GIVE_UPS} times in a day. "
            f"The last time: {last}. {TAIL}",
        )

    def take_back(self, ts: float) -> None:
        """The owner put HECS back in charge: stop watching and ignore signs a week."""
        self.aside_until = self.aside_reason = None
        self.ignore_until = ts + IGNORE_S
        self.give_ups = []
        self._clear()

    def aside(self, ts: float) -> bool:
        """True while HECS is only watching because something else steers."""
        return self.aside_until is not None and ts < self.aside_until

    def until(self, ts: float) -> float | None:
        """When the watching ends, or None when HECS is not aside."""
        return self.aside_until if self.aside(ts) else None

    def reason(self, ts: float) -> str | None:
        """A plain sentence saying what was seen, or None when HECS is not aside."""
        if not self.aside(ts):
            return None
        return self.aside_reason or UNKNOWN

    def _sign(self, ts: float, reason: str) -> None:
        self.aside_until, self.aside_reason = ts + ASIDE_S, reason

    def _ignoring(self, ts: float) -> bool:
        return self.ignore_until is not None and ts < self.ignore_until

    def _clear(self) -> None:
        self.charging.clear()
        self.selling.clear()

    def dump(self) -> dict[str, Any]:
        """State worth keeping, so a restart changes nothing."""
        return {
            "aside_until": self.aside_until,
            "aside_reason": self.aside_reason,
            "ignore_until": self.ignore_until,
            "give_ups": [[ts, what] for ts, what in self.give_ups],
        }

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        self.aside_until = _saved_time(data.get("aside_until"))
        reason = data.get("aside_reason")
        self.aside_reason = reason if isinstance(reason, str) and reason else None
        self.ignore_until = _saved_time(data.get("ignore_until"))
        raw = data.get("give_ups")
        kept: list[tuple[float, str]] = []
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, list | tuple) and len(item) == 2:
                ts = _saved_time(item[0])
                if ts is not None and isinstance(item[1], str):
                    kept.append((ts, item[1]))
        self.give_ups = kept[-KEEP_GIVE_UPS:]


def _saved_time(value: Any) -> float | None:
    number = saved_number(value, float("nan"))
    return number if isfinite(number) else None
