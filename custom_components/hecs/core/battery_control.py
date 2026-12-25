# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Battery command state machine.

Force-charging an inverter and then losing track of it is the most expensive bug a
controller like this can have. So:

* a command is only believed once the measured battery power agrees;
* what HECS started stays HECS's to finish, until the release is sent and settled;
* a command HECS did not give is never adopted or cancelled.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ewma import clamp, saved_number
from .planner import CHARGE, EXPORT, HOLD, SELF_USE

CONFIRM_AFTER_S = 120.0
RETRY_EVERY_S = 60.0
GIVE_UP_AFTER = 5
LAST_RELEASE = 10  # tries with control off, about an hour in all
RENEW_EVERY_S = 600.0
MIN_DWELL_S = 300.0
FORCED_KW = 1.0  # kW: more than meters that do not quite agree show in normal use

_WORDS = {
    CHARGE: "charge",
    HOLD: "hold",
    EXPORT: "export",
    SELF_USE: "return to normal",
}
STILL_GOING = (
    "HECS gave the battery back, but it still charges from the grid or sells. If "
    "nothing else asked for that, set the inverter to self-use in its own app"
)


@dataclass(frozen=True)
class Order:
    """Something to send to the inverter now."""

    mode: str
    kw: float
    target_soc: float
    reason: str


@dataclass
class BatteryControl:
    """Tracks what was asked for and whether it happened."""

    mode: str = SELF_USE
    kw: float = 0.0
    target_soc: float = 100.0
    owned: bool = False
    sent_at: float = float("-inf")
    since: float = float("-inf")
    tries: int = 0
    confirmed: bool = True
    problem: str | None = None
    missed: str | None = None  # an order that was given up and not made good yet
    unsent: bool = False  # the last order never reached the inverter
    going: str | None = None  # a charge or sale on the meters, never in normal use
    ending: tuple[str | None, ...] = ()  # what the last release or hold had to end
    let_go: bool = False  # the meters showed it end after the release
    once: bool = False  # a release that arrived is not repeated
    seen: bool = True  # the battery's power could be read at the last look
    helped_at: float = float("-inf")  # last not held for a car, for the import limit

    @property
    def forced(self) -> bool:
        """Whether the meters show a charge or sale that normal use never does."""
        return self.going is not None

    @property
    def _never_ended(self) -> bool:
        """Whether an order to end a charge or sale never reached the inverter."""
        return self.unsent and (CHARGE in self.ending or EXPORT in self.ending)

    def look(
        self,
        *,
        batt_in: float | None,
        batt_out: float | None,
        grid_in: float | None,
        grid_out: float | None,
        pv: float | None,
    ) -> None:
        """Note whether the grid fills the battery, or the battery feeds the grid.

        In normal use neither happens, so after a release it means that the inverter
        did not let go. An unknown meter shows nothing.

        A battery that can be read again may be back from being away, so an order that
        never reached it is tried quickly again.
        """
        seen = batt_in is not None or batt_out is not None
        if seen and not self.seen and self.unsent:
            self.tries = 0
        self.seen = seen
        bought = min((batt_in or 0.0) - (pv or 0.0), grid_in or 0.0)
        sold = min(batt_out or 0.0, grid_out or 0.0)
        before, self.going = self.going, None
        if max(bought, sold) > FORCED_KW:
            self.going = CHARGE if bought >= sold else EXPORT
        elif (
            before is not None
            and before in self.ending
            and None not in (batt_in, batt_out, grid_in, grid_out)
        ):
            # Seen to end once. The next charge or sale is somebody else's.
            self.let_go = not self.unsent

    def want(
        self,
        ts: float,
        mode: str,
        kw: float,
        target_soc: float,
        *,
        permitted: bool,
        reason: str = "",
        asked: bool = False,
        ceiling_kw: float | None = None,
        once: bool = False,
    ) -> Order | None:
        """The wish for now. Returns an order when something must be sent.

        `asked` means a person wants this, so it does not wait its turn. `once` means
        that a release is not repeated after it has arrived.
        """
        self.once = once
        if not permitted:
            mode, kw, reason = SELF_USE, 0.0, "Control is switched off"
        if mode == SELF_USE and not self.owned:
            return None
        if mode != self.mode:
            # Letting go is always allowed at once, and so is ending a forced charge
            # or sale: the breaker may need it. A new plan has to wait a little.
            calmer = mode == SELF_USE or (
                mode == HOLD and self.mode in (CHARGE, EXPORT)
            )
            if not calmer and not asked and ts - self.since < MIN_DWELL_S:
                if not self.owned or ts - self.sent_at < RETRY_EVERY_S:
                    return None
                # The new plan waits, but a release that did not arrive or did
                # nothing does not wait with it, nor a hold that never arrived.
                if self.mode == SELF_USE:
                    reason = "Giving the battery back"
                    return self._send(ts, SELF_USE, 0.0, 100.0, reason)
                if self.mode == HOLD and self._never_ended:
                    reason = "Ending the last charge or sale"
                    return self._send(ts, HOLD, 0.0, self.target_soc, reason)
                return None
            if self.tries >= GIVE_UP_AFTER and not self.unsent:
                self.missed = self.mode
            self.since, self.tries, self.problem = ts, 0, None
            calm = mode in (SELF_USE, HOLD)
            self.ending = (self.mode, self.going) if calm else ()
            self.let_go = False
            return self._send(ts, mode, kw, target_soc, reason)
        age = ts - self.sent_at
        if mode == SELF_USE:
            if not self.unsent and (
                once or (not permitted and self.tries >= LAST_RELEASE)
            ):
                # It arrived, and with control off the owner may steer the battery.
                return None
            # Not given up with control on, but repeated less often in the end.
            slow = self.tries >= GIVE_UP_AFTER
            return (
                self._send(ts, mode, kw, target_soc, reason)
                if age >= (RENEW_EVERY_S if slow else RETRY_EVERY_S)
                else None
            )
        step = max(0.2 * self.kw, 0.3)
        moved = abs(kw - self.kw) > step or abs(target_soc - self.target_soc) >= 3
        # The normal deadband must not preserve an order that no longer fits.
        if ceiling_kw is not None and self.kw > ceiling_kw + 1e-6 and kw < self.kw:
            return self._send(ts, mode, kw, target_soc, reason)
        # Less power never waits: the kettle may just have gone on.
        if self.kw - kw > step or (moved and age >= RETRY_EVERY_S):
            return self._send(ts, mode, kw, target_soc, reason)
        if not self.confirmed and age >= RETRY_EVERY_S and self.tries < GIVE_UP_AFTER:
            return self._send(ts, mode, kw, target_soc, reason)
        if age < RENEW_EVERY_S:
            return None
        # Also after giving up: the inverter may have been away and come back.
        confirmed, tries = self.confirmed, self.tries
        order = self._send(ts, mode, kw, target_soc, reason)
        if confirmed:
            self.confirmed, tries = True, 0
        self.tries = tries
        return order

    def _send(
        self, ts: float, mode: str, kw: float, target_soc: float, reason: str
    ) -> Order:
        self.confirmed = False
        self.tries += 1
        self.mode, self.kw, self.target_soc = mode, kw, target_soc
        self.sent_at, self.owned = ts, True
        self.unsent = False
        return Order(mode, kw, target_soc, reason)

    def failed(self, problem: str) -> None:
        """The order could not even be sent."""
        self.problem = f"The inverter did not take the order: {problem}"
        self.unsent = True

    def check(
        self, ts: float, battery_in: float, battery_out: float, soc: float | None
    ) -> None:
        """Compare the last order with what the battery is really doing."""
        if not self.owned:
            return
        if not self.let_go and (ts - self.sent_at < 20 or ts - self.since < 45):
            return
        if self._visible(battery_in, battery_out, soc):
            if self.mode in (CHARGE, EXPORT, self.missed):
                self.missed = None
            self.confirmed, self.tries = True, 0
            self.problem = None
            if self.mode == SELF_USE:
                self.owned = False
                # Trusted, not seen: it does not make good an order that failed.
                self.confirmed = self.missed is None
            elif self.mode == HOLD:
                self.ending = ()  # a charge that starts later is somebody else's
        elif ts - self.since >= CONFIRM_AFTER_S:
            self.confirmed = False
            # The battery cannot ignore an order that never reached the inverter.
            if self.tries >= GIVE_UP_AFTER and not self.unsent:
                self.problem = f"The battery did not {_WORDS[self.mode]} when asked"
            elif self.once and self.mode == SELF_USE and not self.unsent:
                self.problem = STILL_GOING

    def _visible(
        self, battery_in: float, battery_out: float, soc: float | None
    ) -> bool:
        if self.mode == CHARGE:
            full = soc is not None and soc >= min(self.target_soc, 97)
            return full or battery_in >= max(0.25 * self.kw, 0.3)
        if self.mode == EXPORT:
            done = soc is not None and soc <= self.target_soc + 1
            return done or battery_out >= max(0.25 * self.kw, 0.3)
        # Most releases cannot be seen in the power, so a clean send is trusted. Only
        # the charge or sale that HECS had to end, still going, shows that nothing
        # happened. Any other one is not HECS's to end.
        goes_on = self.forced and self.going in self.ending
        if self.mode == HOLD:
            # A battery that still charges gives nothing out either.
            return battery_out <= 0.2 and not goes_on and not self._never_ended
        return not self.unsent and not goes_on

    def dump(self) -> dict[str, Any]:
        """State worth keeping, so a restart still knows what it started."""
        return {
            "mode": self.mode,
            "kw": self.kw,
            "target_soc": self.target_soc,
            "owned": self.owned,
            "unsent": self.unsent,
            "missed": self.missed,
        }

    def load(self, data: Any) -> None:
        """Restore. An owned command is marked unconfirmed, so it gets re-checked.

        Saved before the target was kept, a charge or sale has the full default. A
        release saved without word of its arrival is still owed.
        """
        if isinstance(data, dict) and isinstance(data.get("missed"), str):
            self.missed, self.confirmed = data["missed"], False
        if isinstance(data, dict) and data.get("owned"):
            mode = data.get("mode")
            if mode in _WORDS:
                self.mode, self.owned, self.confirmed = mode, True, False
                self.ending = (CHARGE, EXPORT) if mode == SELF_USE else ()
                self.unsent = mode == SELF_USE and data.get("unsent") is not False
                self.kw = max(saved_number(data.get("kw"), 0.0), 0.0)
                target = saved_number(data.get("target_soc"), self.target_soc)
                self.target_soc = clamp(target, 0.0, 100.0)
