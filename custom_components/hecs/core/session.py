# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Car charging sessions: where each charge came from and what it really cost."""

from __future__ import annotations

from dataclasses import astuple, dataclass, field, fields
from functools import reduce
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number

MAX_GAP_S = 180.0  # longer than this between readings and nobody knows what happened
IDLE_S = 6 * 3600.0  # plugged in and quiet this long, so the next charge is a new one
MIN_KWH = 0.2  # less than this is a test or a blip, not a charge worth a row
CHARGING_KW = 0.05  # below this a charger is only keeping its own lights on
RECENT = 20  # sessions shown to people
KEEP = 120  # sessions kept for totals: a month at four charges a day
SUM_SLACK_KWH = 0.001  # saved parts may differ from the saved total by rounding only


@dataclass(frozen=True)
class Session:
    """One plug-in at home: the energy by source and what it cost."""

    start: float  # epoch seconds
    end: float
    kwh: float = 0.0
    sun_kwh: float = 0.0
    battery_kwh: float = 0.0
    grid_kwh: float = 0.0
    cost: float = 0.0  # what the grid part cost
    lost_credit: float = 0.0  # what the sun part would have earned if sold

    @property
    def sun_share(self) -> float:
        """Share of the energy, 0 to 1, that came from the sun."""
        if self.kwh <= 0:
            return 0.0
        return clamp(self.sun_kwh / self.kwh, 0.0, 1.0)

    @property
    def price(self) -> float:
        """The real cost of one kWh in the car, the sun's lost credit included."""
        if self.kwh <= 0:
            return 0.0
        return (self.cost + self.lost_credit) / self.kwh

    def dump(self) -> list[float]:
        """Compact form for storage."""
        return list(astuple(self))

    @classmethod
    def restore(cls, data: Any) -> Session | None:
        """Rebuild from storage; None when the record is malformed."""
        if not isinstance(data, list) or len(data) != len(fields(cls)):
            return None
        numbers = [saved_number(value, float("nan")) for value in data]
        if not all(isfinite(number) for number in numbers):
            return None
        session = cls(*numbers)
        parts = (session.sun_kwh, session.battery_kwh, session.grid_kwh)
        if session.end < session.start or min(parts) < 0:
            return None
        if abs(sum(parts) - session.kwh) > SUM_SLACK_KWH + 1e-6 * session.kwh:
            return None
        return session


def combine(a: Session, b: Session) -> Session:
    """Two sessions added together, from the first start to the last end."""
    return Session(
        start=min(a.start, b.start),
        end=max(a.end, b.end),
        kwh=a.kwh + b.kwh,
        sun_kwh=a.sun_kwh + b.sun_kwh,
        battery_kwh=a.battery_kwh + b.battery_kwh,
        grid_kwh=a.grid_kwh + b.grid_kwh,
        cost=a.cost + b.cost,
        lost_credit=a.lost_credit + b.lost_credit,
    )


def _step(
    previous: float | None,
    ts: float,
    car_kw: float | None,
    grid_in: float | None,
    battery_out: float | None,
    buy: float | None,
    sell: float | None,
) -> Session | None:
    """The energy since the last reading, split by source. None counts nothing."""
    if previous is None or not 0 < ts - previous <= MAX_GAP_S:
        return None
    if car_kw is None or grid_in is None or battery_out is None:
        return None
    if buy is None or sell is None:
        return None
    if not all(isfinite(v) for v in (car_kw, grid_in, battery_out, buy, sell)):
        return None
    car = max(car_kw, 0.0)
    if car < CHARGING_KW:
        return None
    # The car is the last load added, so it takes what is bought first, then the
    # home battery, and only the rest is sun.
    grid = min(car, max(grid_in, 0.0))
    battery = min(car - grid, max(battery_out, 0.0))
    sun = car - grid - battery
    hours = (ts - previous) / 3600
    return Session(
        start=previous,
        end=ts,
        kwh=car * hours,
        sun_kwh=sun * hours,
        battery_kwh=battery * hours,
        grid_kwh=grid * hours,
        cost=grid * hours * buy,
        lost_credit=sun * hours * sell,
    )


@dataclass
class Sessions:
    """Charging sessions for one car at home, one plug-in each.

    A session runs from the first energy until the car is unplugged, or until it
    has sat plugged in for 6 hours without charging. Each reading covers the time
    since the one before, using this reading's powers. A gap over 180 s counts no
    energy, and so does a reading with any unknown power or price.

    With two cars, make one `Sessions` per car and give each its own `car_kw`.
    So that both do not claim the same bought power, give the second car
    `grid_in` less the grid part of the first car's power in the same reading.
    """

    active: Session | None = None
    closed: list[Session] = field(default_factory=list)  # newest first
    last_ts: float | None = None

    def update(
        self,
        ts: float,
        *,
        plugged: bool | None,
        car_kw: float | None,
        grid_in: float | None,
        battery_out: float | None,
        buy: float | None,
        sell: float | None,
    ) -> Session | None:
        """Feed one reading. Returns the session that has just closed, if any."""
        if not isfinite(ts):
            return None
        previous, self.last_ts = self.last_ts, ts
        if plugged is False:
            return self._close()
        done = None
        if self.active is not None and ts - self.active.end >= IDLE_S:
            done = self._close()
        if plugged is None:
            return done
        step = _step(previous, ts, car_kw, grid_in, battery_out, buy, sell)
        if step is not None:
            self.active = step if self.active is None else combine(self.active, step)
        return done

    def _close(self) -> Session | None:
        done, self.active = self.active, None
        if done is None or done.kwh < MIN_KWH:
            return None
        self.closed.insert(0, done)
        del self.closed[KEEP:]
        return done

    @property
    def current(self) -> Session | None:
        """The open session so far."""
        return self.active

    @property
    def last(self) -> Session | None:
        """The newest closed session."""
        return self.closed[0] if self.closed else None

    @property
    def recent(self) -> tuple[Session, ...]:
        """Closed sessions, newest first, at most 20."""
        return tuple(self.closed[:RECENT])

    def totals(self, since: float) -> Session | None:
        """All kept closed sessions that ended after `since`, added together."""
        picked = [session for session in self.closed if session.end > since]
        return reduce(combine, picked) if picked else None

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart, the open session included."""
        return {
            "active": None if self.active is None else self.active.dump(),
            "closed": [session.dump() for session in self.closed],
            "ts": self.last_ts,
        }

    def load(self, data: Any) -> None:
        """Restore saved state, dropping anything malformed."""
        if not isinstance(data, dict):
            return
        self.active = Session.restore(data.get("active"))
        saved = data.get("closed")
        kept = (
            [Session.restore(item) for item in saved] if isinstance(saved, list) else []
        )
        good = [session for session in kept if session is not None]
        self.closed = sorted(good, key=lambda session: session.end, reverse=True)[:KEEP]
        ts = saved_number(data.get("ts"), float("nan"))
        self.last_ts = ts if isfinite(ts) else None
