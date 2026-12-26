# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stop selling while selling costs money.

On some plans the selling price drops below zero for a few hours. If the owner has
picked the inverter's export limit setting, HECS sets it to zero for that time,
checks on the meter that the selling really stopped, and puts the owner's value back
afterwards. The house and the battery still use all the sun.

What HECS saved is always put back: a restart, a switch-off or a failed test all end
in the owner's value being written again.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number

OFF = "off"
WAITING = "waiting"
TESTING = "testing"
ON = "on"
FAILED = "failed"
STATES = (OFF, WAITING, TESTING, ON, FAILED)

START_S = 60.0  # a price below zero for a minute is real, not a blip
TEST_S = 120.0  # inverters take a few readings to obey a new limit
END_S = 60.0  # selling must pay for a minute before the limit goes back
UNKNOWN_END_S = 900.0  # a price unknown this long might be paying again
RETRY_S = 60.0  # give the inverter time to report before writing again
SLOW_RETRY_S = 900.0  # after the quick tries, keep trying this often
SETTLE_S = 120.0  # an inverter may show values on the way for this long after a write
HAND_S = 60.0  # another value must stay this long to count as the owner's change
ZERO_SHARE = 0.05  # some inverters cannot go to 0; this share of the old value is zero
STOPPED_KW = 0.15  # kW: below this the meter is showing noise, not selling
STOPPED_READS = 3  # three quiet readings in a row prove it stopped
MAX_REWRITES = 3  # a zero that keeps bouncing back is a setting that will not hold
MAX_RESTORES = 5  # writes of the owner's value before telling them
CLOSE_SHARE = 0.01  # a read-back within 1% is the value that was written
CLOSE_ABS = 0.01  # or within 0.01 for small values

START_REASON = "Selling costs money right now, so nothing is sent to the grid"
END_REASON = "Selling pays again, so your export limit is back"
BACK_REASON = "Putting your export limit back"
ON_NOTE = "Not selling while the price is below zero"
WAITING_NOTE = "The selling price is below zero. Selling stops if it stays there."
TESTING_NOTE = "Checking on the meter that selling has stopped"
FAILED_NOTE = (
    "The export limit did not stop the selling, so it was put back. "
    "Check the setting you picked."
)
STUCK_NOTE = (
    "The export limit kept going back to its old value, so it was put back. "
    "Check the setting you picked."
)
HAND_NOTE = "You changed the export limit, so HECS left it alone"
LOST_NOTE = (
    "HECS was stopping the selling when it restarted and lost your export limit. "
    "Check that the limit is not still at zero."
)


def _close(value: float, target: float) -> bool:
    return abs(value - target) <= max(CLOSE_SHARE * abs(target), CLOSE_ABS)


def _zero(value: float, owner: float) -> bool:
    """True for zero, and for the lowest value an inverter that cannot do zero shows."""
    return value <= max(ZERO_SHARE * abs(owner), CLOSE_ABS)


def _other(value: float | None, owner: float) -> bool:
    """True for a value that is neither the zero nor the owner's saved value."""
    return value is not None and not _zero(value, owner) and not _close(value, owner)


def _number(value: float | None) -> float | None:
    return value if value is not None and isfinite(value) else None


@dataclass(frozen=True)
class Write:
    """A value to write to the export limit setting now."""

    value: float
    reason: str


@dataclass
class Curtail:
    """Sets the export limit to zero while selling costs money."""

    _state: str = OFF
    saved: float | None = None
    pending: float | None = None
    rewrites: int = 0
    restores: int = 0
    blocked: bool = False
    message: str | None = None
    name: str | None = None  # what the owner calls the setting, for the message
    below_since: float | None = None
    above_since: float | None = None
    unknown_since: float | None = None
    odd_since: float | None = None
    written_at: float = float("-inf")
    last_write: float = float("-inf")
    quiet: int = 0
    unread_since: float | None = None  # the meter is away during the check

    @property
    def active(self) -> bool:
        """True while HECS holds the export limit at zero."""
        return self._state in (TESTING, ON)

    @property
    def state(self) -> str:
        """One of off, waiting, testing, on or failed."""
        return self._state

    @property
    def note(self) -> str | None:
        """A plain sentence for the dashboard, or None with nothing to say."""
        if self._state == ON:
            return ON_NOTE
        if self._state == TESTING:
            return TESTING_NOTE
        if self._state == WAITING:
            return WAITING_NOTE
        return self.message

    def new_day(self) -> None:
        """Allow another try after a failed one."""
        if self._state == FAILED:
            self._state = OFF
            self.message = None
            self.rewrites = 0

    def decide(
        self,
        ts: float,
        *,
        enabled: bool,
        sell: float | None,
        grid_out: float | None,
        current: float | None,
    ) -> Write | None:
        """What to write to the export limit now, if anything."""
        sell, grid_out, current = _number(sell), _number(grid_out), _number(current)
        if not enabled:
            return self._let_go(ts, current)
        if self.active:
            return self._hold(ts, sell, grid_out, current)
        restore = self._restore(ts, current)
        self._watch_price(ts, sell)
        if restore is not None or self.pending is not None or self._state == FAILED:
            return restore
        return self._maybe_start(ts, current)

    def _let_go(self, ts: float, current: float | None) -> Write | None:
        """Switched off or only watching: put back what HECS holds, until it reads back."""
        self.below_since = self.above_since = self.unknown_since = None
        if self.active and self.saved is not None:
            if _other(current, self.saved):
                if ts - self.last_write >= SETTLE_S:
                    self._hand_change(ts)
                return None
            return self._give_back(ts, OFF, BACK_REASON, None)
        self.odd_since = None
        if self._state != FAILED:
            self._state = OFF
        return self._restore(ts, current)

    def close(self, ts: float, current: float | None) -> Write | None:
        """HECS stops now: what to write back, as nobody is there to look again.

        A value the owner may have set is left alone, and what HECS holds stays
        saved, so the next start can find out whose it is.
        """
        current = _number(current)
        if self.active and self.saved is not None:
            if _other(current, self.saved) and ts - self.last_write >= SETTLE_S:
                return None
            return self._give_back(ts, OFF, BACK_REASON, None)
        if self.pending is None:
            return None
        if current is not None and not _zero(current, self.pending):
            return None  # already back, or the owner's own value
        return Write(self.pending, BACK_REASON)

    def _watch_price(self, ts: float, sell: float | None) -> None:
        if sell is None:
            self.below_since = None
        elif sell >= 0:
            self.below_since = None
            if self.blocked:
                self.blocked, self.message = False, None
        elif self.below_since is None:
            self.below_since = ts

    def _maybe_start(self, ts: float, current: float | None) -> Write | None:
        if self.blocked or self.below_since is None:
            self._state = OFF
            return None
        if current is not None and current <= 0:
            # The owner already blocks selling.
            self._state = OFF
            return None
        if current is None or ts - self.below_since < START_S:
            self._state = WAITING
            return None
        self.saved, self.message = current, None
        self.rewrites = 0
        self.above_since = self.unknown_since = None
        self._state = TESTING
        return self._write_zero(ts)

    def _write_zero(self, ts: float) -> Write:
        self.written_at = self.last_write = ts
        self.quiet = 0
        self.unread_since = None
        return Write(0.0, START_REASON)

    def _hold(
        self,
        ts: float,
        sell: float | None,
        grid_out: float | None,
        current: float | None,
    ) -> Write | None:
        saved = self.saved
        if saved is None:  # cannot happen while active; never hold without a way back
            self._state = OFF
            return None
        moving = _other(current, saved)
        if moving:
            if ts - self.last_write >= SETTLE_S:
                self._hand_change(ts)
                return None
            current = None  # just after a write the inverter may be on its way
        elif current is not None:
            self.odd_since = None
        if self._ended(ts, sell):
            if moving:
                return None  # or it is the owner's own value: wait until that is clear
            return self._give_back(ts, OFF, END_REASON, None)
        if current is not None and _close(current, saved):
            return self._stuck(ts)
        if self._state == TESTING:
            return self._test(ts, grid_out)
        return None

    def _hand_change(self, ts: float) -> None:
        """Neither zero nor the saved value, and it is not on its way.

        A value that stays is the owner's own change. Nothing is written while that
        is being found out, so their value is never undone.
        """
        if self.odd_since is None:
            self.odd_since = ts
        if ts - self.odd_since < HAND_S:
            return
        self.saved = None
        self.odd_since = None
        self.below_since = self.above_since = self.unknown_since = None
        self.blocked, self.message = True, HAND_NOTE
        self._state = OFF

    def _ended(self, ts: float, sell: float | None) -> bool:
        if sell is None:
            self.above_since = None
            if self.unknown_since is None:
                self.unknown_since = ts
        elif sell >= 0:
            self.unknown_since = None
            if self.above_since is None:
                self.above_since = ts
        else:
            self.above_since = self.unknown_since = None
        paying = self.above_since is not None and ts - self.above_since >= END_S
        unknown = (
            self.unknown_since is not None and ts - self.unknown_since >= UNKNOWN_END_S
        )
        return paying or unknown

    def _stuck(self, ts: float) -> Write | None:
        """The zero did not stick: write it again a few times, then give up."""
        if ts - self.last_write < RETRY_S:
            return None
        if self.rewrites >= MAX_REWRITES:
            return self._give_back(ts, FAILED, BACK_REASON, STUCK_NOTE)
        self.rewrites += 1
        self._state = TESTING
        return self._write_zero(ts)

    def _test(self, ts: float, grid_out: float | None) -> Write | None:
        if grid_out is None:
            # Nobody can tell now, so this time does not count for the two minutes.
            self.quiet = 0
            if self.unread_since is None:
                self.unread_since = ts
            return None
        if self.unread_since is not None:
            self.written_at += ts - self.unread_since
            self.unread_since = None
        if grid_out <= STOPPED_KW:
            self.quiet += 1
        else:
            self.quiet = 0
        if self.quiet >= STOPPED_READS:
            self._state = ON
            return None
        if not isfinite(self.written_at):
            # A restart broke off the check. The two minutes start again.
            self.written_at = ts
            return None
        if ts - self.written_at >= TEST_S:
            return self._give_back(ts, FAILED, BACK_REASON, FAILED_NOTE)
        return None

    def _give_back(
        self, ts: float, state: str, reason: str, message: str | None
    ) -> Write | None:
        value = self.saved
        self.saved = None
        self.odd_since = None
        self.below_since = self.above_since = self.unknown_since = None
        self._state, self.message = state, message
        if value is None:  # pragma: no cover - _hold never gets here without one
            return None
        self.pending, self.restores, self.last_write = value, 1, ts
        return Write(value, reason)

    def _restore(self, ts: float, current: float | None) -> Write | None:
        """Keep writing the owner's value until the setting reads it."""
        pending = self.pending
        if pending is None:
            return None
        told = self.restores > MAX_RESTORES
        if current is not None:
            if _close(current, pending):
                self.pending = None
                if told:
                    self.message = None
                return None
            if _other(current, pending):
                # On its way back, or somebody's own value: never written over.
                if ts - self.last_write < SETTLE_S:
                    return None
                # Somebody set a value of their own: theirs wins.
                self.pending = None
                if told:
                    self.message = None
                return None
        if ts - self.last_write < (SLOW_RETRY_S if told else RETRY_S):
            return None
        if self.restores >= MAX_RESTORES:
            # The quick tries are used up. Say so, and keep trying slowly: a limit
            # left at zero would throw the owner's selling away for good.
            self.restores = MAX_RESTORES + 1
            which = f" ({self.name})" if self.name else ""
            self.message = (
                f"The export limit{which} could not be put back to {pending:g} yet. "
                "HECS keeps trying. You can also set it by hand."
            )
        else:
            self.restores += 1
        self.last_write = ts
        return Write(pending, BACK_REASON)

    def dump(self) -> dict[str, Any]:
        """State worth keeping, so the owner's value is put back after a restart."""
        return {
            "state": self._state,
            "saved": self.saved,
            "pending": self.pending,
            "rewrites": self.rewrites,
            "restores": self.restores,
            "blocked": self.blocked,
            "message": self.message,
        }

    def load(self, data: Any) -> None:
        """Restore. A hold carries on, and a check that was broken off starts again."""
        if not isinstance(data, dict):
            return
        saved = saved_number(data.get("saved"), float("nan"))
        pending = saved_number(data.get("pending"), float("nan"))
        state = data.get("state")
        self.saved = saved if saved > 0 else None
        self.pending = pending if pending > 0 else None
        lost = state in (TESTING, ON) and self.saved is None
        if state in (TESTING, ON):
            self._state = state if self.saved is not None else OFF
        elif state == FAILED:
            self._state = FAILED
        else:
            self._state = OFF
        if not self.active:
            self.saved = None
        self.rewrites = int(
            clamp(saved_number(data.get("rewrites"), 0), 0, MAX_REWRITES)
        )
        self.restores = int(
            clamp(saved_number(data.get("restores"), 0), 0, MAX_RESTORES + 1)
        )
        self.blocked = data.get("blocked") is True
        message = data.get("message")
        self.message = message if isinstance(message, str) else None
        if lost:
            self.message = LOST_NOTE
