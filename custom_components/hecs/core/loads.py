# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Things that can wait for spare sun or cheap power: pool, hot water, air-con."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .ewma import saved_number

OFF = "off"
SOLAR = "solar"
CHEAP = "cheap"
SMART = "smart"
MODES = (OFF, SOLAR, CHEAP, SMART)

START_HOLD_S = 120.0
STOP_HOLD_S = 300.0

# A stop that did not work is asked again a minute later, and after five orders in a
# row every ten minutes. A step may come a little early, so this is a bit less.
STOP_TRIES = 5
STOP_RETRY_S = 55.0
STOP_SLOW_S = 590.0

DONE = "Already done"
WAITING = "Waiting for spare sun"
EMPTY = "Not needed while the house is empty"


@dataclass(frozen=True)
class LoadSpec:
    """What the owner told us about the load."""

    key: str
    name: str
    kw: float
    daily_minutes: float = 0.0  # 0 means no daily target: run only when it is free
    min_on_s: float = 900.0
    min_off_s: float = 600.0


@dataclass(frozen=True)
class LoadCommand:
    """What to do. `on` None means leave it alone."""

    on: bool | None
    reason: str


@dataclass
class LoadController:
    """Runs one load and respects the people in the house.

    If somebody switches it off, it stays off for the rest of the day. If somebody
    switches it on, HECS never switches it off.
    """

    spec: LoadSpec
    ours: bool = False
    hands_off: bool = False
    run_until: float | None = None
    minutes_today: float = 0.0
    switched_at: float = float("-inf")
    enough_since: float | None = None
    short_since: float | None = None
    last_ts: float | None = None
    last_on: bool = False
    last_delivered: bool = False
    awaiting_on: float | None = None
    _asked_off: bool = field(default=False, repr=False)
    _restored: bool = field(default=False, repr=False)
    _just_asked: bool = field(default=False, repr=False)  # no reading since run_for
    _stops: int = field(default=0, repr=False)  # orders to stop in a row
    _stop_reason: str = field(default="", repr=False)
    _seen_at: float | None = field(default=None, repr=False)
    _may_wait: bool = field(default=False, repr=False)
    # When the run began that an order to stop did not end.
    _run_from: float | None = field(default=None, repr=False)

    def new_day(self) -> None:
        """Forget yesterday's run time and any hand-off."""
        self.minutes_today = 0.0
        self.hands_off = False

    def observe(self, ts: float, is_on: bool | None, *, delivered: bool = True) -> None:
        """Track run time and notice a person taking over."""
        if self._restored:  # a time to come was saved before the clock was set back
            if self.awaiting_on is not None and self.awaiting_on > ts:
                self.awaiting_on = None
            if self.switched_at > ts:
                self.switched_at = float("-inf")
        if self.awaiting_on is not None:
            if is_on is True:
                self.awaiting_on = None
            elif is_on is False and ts - self.awaiting_on >= 120:
                # Do not claim a later manual start after a failed request. A switch
                # that cannot be read has not said that it failed.
                self.ours = False
                self.awaiting_on = None
        if is_on is None:
            self.last_ts = None
            self._stops = 0  # it could not answer: ask at once when it is back
            return
        if self._restored:
            self._restored = False
            # A load that was on when we left and is off now had a stop we did not see.
            self.last_on = (self.ours or self.last_on) and self.awaiting_on is None
        if is_on and (not self.ours or ts - self.switched_at >= 120):
            # Somebody else's run, or an order to stop that did not work. A later stop
            # is not HECS's.
            self._asked_off = False
        if (
            self.last_ts is not None
            and self.last_on
            and self.last_delivered
            and delivered
            and 0 < ts - self.last_ts <= 180
        ):
            self.minutes_today += (ts - self.last_ts) / 60
        if self.last_on and not is_on:
            self._run_from = None
            if not self._asked_off:  # somebody else's stop needs its rest too
                self.switched_at = ts
            # A stop by hand also ends a run on a load that a person had started, but
            # it cannot be an answer to a run that was asked for only after it.
            running = self.ours or (self.run_until or 0.0) > ts
            if running and not self._asked_off and not self._just_asked:
                self.hands_off, self.run_until = True, None
            self.ours = self._asked_off = False
        self._just_asked = False
        self.last_ts = self._seen_at = ts
        self.last_on = is_on
        self.last_delivered = delivered

    def run_for(self, ts: float, minutes: float) -> None:
        """A person pressed 'run now'."""
        self.run_until, self.hands_off = ts + minutes * 60, False
        self._just_asked = True

    def stop(self, ts: float, is_on: bool | None, reason: str) -> LoadCommand:
        """Switch off what HECS started, whatever else was asked for, and at once."""
        self._may_wait = False
        self.run_until = None
        if is_on is None:
            return LoadCommand(None, "Not available")
        return self._switch(False, is_on, ts, reason)

    def wait_out(self, ts: float, is_on: bool | None, reason: str) -> LoadCommand:
        """Start nothing. What HECS started stops after its shortest run."""
        self._may_wait, self._seen_at = self._seen_at == ts, None
        self.enough_since = self.short_since = None
        if is_on is None:
            return LoadCommand(None, "Not available")
        if self.run_until is not None and ts >= self.run_until:
            self.run_until = None
        if self.hands_off:
            return LoadCommand(None, "Switched off by hand, so leaving it off today")
        if not is_on:
            return LoadCommand(None, reason)
        if not self.ours:
            return LoadCommand(None, "Switched on by hand, so leaving it on")
        if ts - self.on_since < self.spec.min_on_s:
            return LoadCommand(None, "The grid is off. Finishing its shortest run")
        return self._switch(False, is_on, ts, reason)

    def decide(
        self,
        mode: str,
        ts: float,
        is_on: bool | None,
        spare_kw: float,
        *,
        cheap: bool = False,
        booked: bool = False,
        allowed: bool = True,
        away: bool = False,
        satisfied: bool = False,
        room_kw: float = float("inf"),
    ) -> LoadCommand:
        """One decision. spare_kw already includes what this load is using."""
        # Only a regular step, which begins with a reading, comes round again. The last
        # order before HECS closes is given between two steps and has to go out.
        self._may_wait, self._seen_at = self._seen_at == ts, None
        if is_on is None:
            return LoadCommand(None, "Not available")
        fits = room_kw + 1e-6 >= self.spec.kw
        if self.run_until is not None:
            if ts < self.run_until:
                if not is_on and not fits:
                    return LoadCommand(
                        None, "Waiting for enough power for the full load"
                    )
                return self._switch(True, is_on, ts, "Running because you asked")
            self.run_until = None
            return self._switch(False, is_on, ts, "The run you asked for has finished")
        if self.hands_off:
            return LoadCommand(None, "Switched off by hand, so leaving it off today")
        if is_on and not self.ours:
            return LoadCommand(None, "Switched on by hand, so leaving it on")
        if mode == OFF:
            return self._switch(False, is_on, ts, "Control is off")
        if satisfied:
            return self._hold(False, is_on, ts, DONE)
        if away:
            return self._switch(False, is_on, ts, EMPTY)
        if not allowed:
            return self._switch(False, is_on, ts, "Outside its allowed hours")
        target = self.spec.daily_minutes
        if target and self.minutes_today >= target:
            return self._switch(False, is_on, ts, "Today's run is complete")
        # A partial energy booking cannot throttle a fixed-power switch.
        # Wait before claiming ownership or touching minimum-run timers.
        if not is_on and not fits:
            self.enough_since = None
            return LoadCommand(None, "Waiting for enough power for the full load")
        if (mode == CHEAP and cheap) or (mode == SMART and booked):
            return self._hold(True, is_on, ts, "Running on cheap power")
        return self._solar(is_on, ts, spare_kw)

    @property
    def on_since(self) -> float:
        """When its run began. An order to stop that did not work does not end it."""
        return self.switched_at if self._run_from is None else self._run_from

    def _solar(self, is_on: bool, ts: float, spare_kw: float) -> LoadCommand:
        if spare_kw >= self.spec.kw * (0.5 if is_on else 1.0):
            self.short_since = None
            if self.enough_since is None:
                self.enough_since = ts
            if is_on or ts - self.enough_since >= START_HOLD_S:
                return self._hold(True, is_on, ts, "Running on spare sun")
            return LoadCommand(None, "Checking that the spare sun lasts")
        self.enough_since = None
        if self.short_since is None:
            self.short_since = ts
        if is_on and ts - self.short_since < STOP_HOLD_S:
            return LoadCommand(None, "Riding through a cloud")
        return self._hold(False, is_on, ts, WAITING)

    def _hold(self, on: bool, is_on: bool, ts: float, reason: str) -> LoadCommand:
        """Switch, but never faster than the equipment likes."""
        wait = self.spec.min_on_s if is_on else self.spec.min_off_s
        since = self.on_since if is_on else self.switched_at
        if on != is_on and ts - since < wait:
            return LoadCommand(None, "Waiting so it is not switched too often")
        return self._switch(on, is_on, ts, reason)

    def _switch(self, on: bool, is_on: bool, ts: float, reason: str) -> LoadCommand:
        if on == is_on or (not on and not self.ours):
            return LoadCommand(None, reason)
        if on:
            self._stops, self._run_from = 0, None
            self.ours = True
            self.awaiting_on = ts
        elif self._too_soon(ts, reason):
            return LoadCommand(None, reason)
        elif self._run_from is None:
            self._run_from = self.switched_at
        self.switched_at = ts
        self._asked_off = not on
        return LoadCommand(on, reason)

    def _too_soon(self, ts: float, reason: str) -> bool:
        """Whether an order to stop that did not work has to wait to be given again."""
        if reason != self._stop_reason:
            self._stop_reason, self._stops = reason, 0
        wait = STOP_RETRY_S if self._stops < STOP_TRIES else STOP_SLOW_S
        if self._may_wait and self._stops and 0 <= ts - self.switched_at < wait:
            return True
        self._stops += 1
        return False

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart, also one that spans midnight."""
        return {
            "ours": self.ours,
            "hands_off": self.hands_off,
            "run_until": self.run_until,
            "minutes_today": self.minutes_today,
            "awaiting_on": self.awaiting_on,
            "last_on": self.last_on,
            "asked_off": self._asked_off,
            "switched_at": self.switched_at if isfinite(self.switched_at) else None,
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        self.ours = bool(data.get("ours"))
        self.hands_off = bool(data.get("hands_off"))
        self.minutes_today = max(saved_number(data.get("minutes_today"), 0.0), 0.0)
        until = data.get("run_until")
        self.run_until = float(until) if isinstance(until, int | float) else None
        awaiting = saved_number(data.get("awaiting_on"), -1.0)
        self.awaiting_on = awaiting if awaiting >= 0 else None
        self.last_on = data.get("last_on") is True
        self._asked_off = data.get("asked_off") is True
        # Still on after a lost stop: when that run began was not saved, but its stop
        # was due.
        self._run_from = float("-inf") if self._asked_off else None
        self.switched_at = saved_number(data.get("switched_at"), float("-inf"))
        self._restored = True
