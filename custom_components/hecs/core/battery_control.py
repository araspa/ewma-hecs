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
RENEW_EVERY_S = 600.0
MIN_DWELL_S = 300.0
FORCED_KW = 1.0  # kW: more than meters that do not quite agree show in normal use

_WORDS = {
    CHARGE: "charge",
    HOLD: "hold",
    EXPORT: "export",
    SELF_USE: "return to normal",
}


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
    unsent: bool = False  # the last order never reached the inverter
    forced: bool = False  # the meters show a charge or sale that normal use never does
    seen: bool = True  # the battery's power could be read at the last look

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
        self.forced = max(bought, sold) > FORCED_KW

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
    ) -> Order | None:
        """The wish for now. Returns an order when something must be sent.

        `asked` means a person wants this, so it does not wait its turn.
        """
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
                return None
            self.since, self.tries, self.problem = ts, 0, None
            return self._send(ts, mode, kw, target_soc, reason)
        age = ts - self.sent_at
        if mode == SELF_USE:
            # Never given up, but repeated less often in the end.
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
        if not self.owned or ts - self.sent_at < 20 or ts - self.since < 45:
            return
        if self._visible(battery_in, battery_out, soc):
            self.confirmed, self.tries = True, 0
            self.problem = None
            if self.mode == SELF_USE:
                self.owned = False
        elif ts - self.since >= CONFIRM_AFTER_S:
            self.confirmed = False
            # The battery cannot ignore an order that never reached the inverter.
            if self.tries >= GIVE_UP_AFTER and not self.unsent:
                self.problem = f"The battery did not {_WORDS[self.mode]} when asked"

    def _visible(
        self, battery_in: float, battery_out: float, soc: float | None
    ) -> bool:
        if self.mode == CHARGE:
            full = soc is not None and soc >= min(self.target_soc, 97)
            return full or battery_in >= max(0.25 * self.kw, 0.3)
        if self.mode == EXPORT:
            done = soc is not None and soc <= self.target_soc + 1
            return done or battery_out >= max(0.25 * self.kw, 0.3)
        if self.mode == HOLD:
            return battery_out <= 0.2
        # Most releases cannot be seen in the power, so a clean send is trusted. Only
        # a charge or sale that is still going shows that nothing happened.
        return not self.unsent and not self.forced

    def dump(self) -> dict[str, Any]:
        """State worth keeping, so a restart still knows what it started."""
        return {
            "mode": self.mode,
            "kw": self.kw,
            "target_soc": self.target_soc,
            "owned": self.owned,
        }

    def load(self, data: Any) -> None:
        """Restore. An owned command is marked unconfirmed, so it gets re-checked.

        Saved before the target was kept, a charge or sale has the full default.
        """
        if isinstance(data, dict) and data.get("owned"):
            mode = data.get("mode")
            if mode in _WORDS:
                self.mode, self.owned, self.confirmed = mode, True, False
                self.kw = max(saved_number(data.get("kw"), 0.0), 0.0)
                target = saved_number(data.get("target_soc"), self.target_soc)
                self.target_soc = clamp(target, 0.0, 100.0)
