# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Raise a setting for a while, then put the owner's value back.

Used for a car's own charge limit (raised for a trip) and a hot water tank's
temperature (raised while it runs on spare sun). The owner's value is the one
that matters, so:

* HECS only ever raises, and remembers what it found so it can put it back;
* a change made by hand while raised wins, and HECS stops raising until it has
  wanted nothing once;
* a raise that does not stick is tried again a few times, then left alone, still
  remembering the owner's value;
* putting the owner's value back is never given up: after the quick tries it is
  tried again every hour until the setting shows it;
* a device that rounds what it is given (92 becomes 90) is not taken for a change
  by hand, however late it answers;
* a raise that never showed can still show after HECS stopped wanting it, so the
  owner's value is remembered for another hour. In that hour only the exact value
  HECS wrote is put back: any other value is the owner's;
* the owner's value survives a restart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .ewma import saved_number

RETRY_S = 120.0  # a sleeping car can take a minute or two to accept a write
RETRIES = 3  # write again this many times in a row, then stop waking it up
SLOW_RETRY_S = 3600.0  # after that, the owner's value is tried again this often
SETTLE_S = 60.0  # a setting can take this long to show a write
ROUND = 5.0  # a device may round what it is given by up to this much
NOTHING = float("nan")  # a stand-in for "no wanted value seen yet"


def _value(value: Any) -> float | None:
    """A finite number, or None."""
    number = saved_number(value, NOTHING)
    return number if isfinite(number) else None


def _near(a: float, b: float | None, tolerance: float) -> bool:
    return b is not None and abs(a - b) <= tolerance


@dataclass
class Raised:
    """One setting that HECS may raise for a while and later put back."""

    saved: float | None = None  # the owner's value to put back
    written: float | None = None  # the raised value HECS last wrote
    before: float | None = None  # the raised value it showed before that one
    shown: float | None = None  # what the device shows for it, when it rounds
    confirmed: bool = False  # the value last written has been seen on the device
    late: set[float] = field(default_factory=set)  # older writes it may still show
    hands_off: bool = False
    restoring: bool = False
    sent_at: float = float("-inf")
    tries: int = 0
    odd_since: float | None = None
    over_at: float | None = None  # the wish ended while the raise had never shown
    last_wanted: float | None = NOTHING

    @property
    def held(self) -> bool:
        """True while HECS has the setting raised."""
        return self.saved is not None

    def decide(
        self,
        ts: float,
        *,
        current: float | None,
        wanted: float | None,
        tolerance: float = 0.5,
    ) -> float | None:
        """The value to write now, or None to write nothing."""
        tolerance = max(tolerance, 0.0) if isfinite(tolerance) else 0.5
        wanted = _value(wanted)
        if wanted is None:
            self.hands_off = False
        if not self._same_wanted(wanted, tolerance):
            self.tries = 0
        self.last_wanted = wanted
        # A time noted while the clock was ahead counts as now, not as a time to come.
        self.sent_at = min(self.sent_at, ts)
        if self.odd_since is not None:
            self.odd_since = min(self.odd_since, ts)
        now = _value(current)
        if now is None:
            return None
        if self.saved is None:
            return self._raise(ts, now, wanted, tolerance)
        return self._while_held(ts, now, wanted, self.saved, tolerance)

    def _same_wanted(self, wanted: float | None, tolerance: float) -> bool:
        last = self.last_wanted
        if wanted is None or last is None:
            return wanted is None and last is None
        return abs(wanted - last) <= tolerance

    def _raise(
        self, ts: float, current: float, wanted: float | None, tolerance: float
    ) -> float | None:
        if wanted is None or self.hands_off or wanted <= current + tolerance:
            return None
        self.saved = current
        return self._send(ts, wanted, restore=False)

    def _rounded(self, current: float, saved: float, tolerance: float) -> bool:
        """The written value never showed, and this one is close to it.

        The device rounded what it was given, so this value is ours too. A sleeping
        car may show it hours after the write, or after a restart.
        """
        if self.written is None or self.confirmed or self.shown is not None:
            return False
        if self.over_at is not None:
            return False  # the wish is over, so a value close by can be the owner's
        known = (saved, self.written, self.before, *self.late)
        if current < saved or any(_near(current, one, tolerance) for one in known):
            return False
        return abs(current - self.written) <= ROUND

    def _may_still_show(self, ts: float) -> bool:
        """The raise was never seen, so a sleeping car can still show it later."""
        seen = self.confirmed or self.restoring or self.shown is not None
        if self.written is None or seen:
            return False
        self.over_at = ts if self.over_at is None else min(self.over_at, ts)
        return ts - self.over_at < SLOW_RETRY_S

    def _while_held(
        self,
        ts: float,
        current: float,
        wanted: float | None,
        saved: float,
        tolerance: float,
    ) -> float | None:
        restore = wanted is None or wanted <= saved
        if not restore:
            self.over_at = None
        target = saved if restore or wanted is None else wanted
        sent = not restore and _near(target, self.written, tolerance)
        if self._rounded(current, saved, tolerance):
            self.shown = current
        if _near(current, target, tolerance) or (
            sent and _near(current, self.shown, tolerance)
        ):
            self.odd_since, self.tries = None, 0
            if restore:
                if not self._may_still_show(ts):
                    self._release()
                return None
            if not sent:
                self.before, self.written, self.shown = self.written, target, None
            self.restoring, self.confirmed = False, True
            self.late.clear()
            return None
        ours = (saved, self.written, self.before, self.shown, *self.late)
        # Once the raised value was seen on the device, the owner's old value
        # coming back is the owner's doing, not a write that got lost.
        back = not restore and self.confirmed and _near(current, saved, tolerance)
        if back or not any(_near(current, value, tolerance) for value in ours):
            self._by_hand(ts, wanted)
            return None
        self.odd_since = None
        if restore != self.restoring or (not restore and not sent):
            # A raised value that shows now may go on showing for a while.
            shows = current if current > saved + tolerance else self.written
            return self._send(ts, target, restore=restore, shows=shows)
        if ts - self.sent_at < RETRY_S:
            return None
        if self.tries >= RETRIES:
            # Raising is given up, so a sleeping car is left asleep. The owner's
            # value is not: it is tried again every hour until it shows.
            if not restore or ts - self.sent_at < SLOW_RETRY_S:
                return None
        else:
            self.tries += 1
        self.sent_at = ts
        return target

    def _by_hand(self, ts: float, wanted: float | None) -> None:
        """Somebody changed it by hand. Believe it once it has settled."""
        if self.odd_since is None:
            self.odd_since = ts
            return
        if ts - self.odd_since < SETTLE_S:
            return
        self._release()
        self.hands_off = wanted is not None

    def _send(
        self, ts: float, value: float, *, restore: bool, shows: float | None = None
    ) -> float:
        if restore:
            if self.confirmed and self.shown is None:
                # Seen as it was written, so nothing else counts as rounded.
                self.shown = self.written
        else:
            if self.written is not None:
                self.late.add(self.written)
            self.before, self.written, self.shown = shows, value, None
        self.restoring, self.confirmed = restore, False  # not seen in place yet
        self.sent_at, self.tries, self.odd_since = ts, 0, None
        return value

    def _release(self) -> None:
        self.saved = self.written = self.before = self.shown = None
        self.restoring = self.confirmed = False
        self.late.clear()
        self.sent_at, self.tries, self.odd_since = float("-inf"), 0, None
        self.over_at = None

    def dump(self) -> dict[str, Any]:
        """State worth keeping, so the owner's value is put back after a restart."""
        data: dict[str, Any] = {
            "saved": self.saved,
            "written": self.written,
            "before": self.before,
            "shown": self.shown,
            "confirmed": self.confirmed,
            "hands_off": self.hands_off,
        }
        if self.over_at is not None:
            data["over_at"] = self.over_at
        return data

    def load(self, data: Any) -> None:
        """Restore saved state, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        self.hands_off = data.get("hands_off") is True
        self.saved = _value(data.get("saved"))
        if self.saved is None:
            self.written = self.before = self.shown = None
            self.confirmed = False
            self.over_at = None
            return
        self.written = _value(data.get("written"))
        self.before = _value(data.get("before"))
        self.shown = _value(data.get("shown"))
        self.confirmed = data.get("confirmed") is True
        # Without it, a limit the owner set close by would be taken for a rounded one.
        self.over_at = _value(data.get("over_at"))
