# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Small helpers for cars: a stuck level, the usual time to leave, a car's timer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number

# Carrying the level on from the energy put in.
GAP_S = 180.0  # a longer gap between calls may hide a stop, so it adds nothing
STUCK_S = 900.0  # most cars report a new level well within a quarter of an hour
STUCK_LIFT = 2.0  # points; less than this is normal rounding in the car's report
MAX_LIFT = 40.0  # points; a carried figure is never trusted further than this
BLIND_S = 12 * 3600.0  # with no reading at all, carry on for half a day at most

# Learning when the car drives off.
HOME_FOR = timedelta(minutes=30)  # shorter stays are a quick stop, not a night home
EARLIEST = 4 * 60  # minute of the day; leavings before 04:00 are not the usual trip
LATEST = 14 * 60  # minute of the day; leavings from 14:00 on are not the morning trip
KEEP = 8  # about two months of each weekday, so a change of routine shows soon
MIN_SAMPLES = 3  # fewer cannot tell a habit from a one-off
MARGIN = 15  # minutes before the usual time the car should be ready by

# Writing a car's own charge timer.
EVERY_S = 1800.0  # a car is woken to write, so not more often than this
STEP = 5  # minutes; car timers are set to the nearest few minutes
MOVE = timedelta(minutes=10)  # smaller changes are not worth waking the car
SHORTEST = timedelta(minutes=10)  # a shorter window is not worth a charge
LONGEST = timedelta(days=1)  # a day or more cannot be written as times of day
HANDS_OFF = timedelta(minutes=30)  # the car may already be acting on the window


def _level(value: Any) -> float | None:
    """A level from 0 to 100, or None."""
    number = saved_number(value, float("nan"))
    return number if 0.0 <= number <= 100.0 else None


def _finite(value: Any) -> float | None:
    number = saved_number(value, float("nan"))
    return number if isfinite(number) else None


@dataclass
class SocCarry:
    """Carries the car's level on when its own reading is stuck or missing."""

    last: float | None = None  # the last known reading
    changed_at: float = 0.0  # when that reading last changed
    seen_at: float = 0.0  # when a reading was last known
    kwh: float = 0.0  # put in since the reading last changed
    carried: bool = False
    last_ts: float | None = field(default=None, repr=False)
    last_kw: float = field(default=0.0, repr=False)

    def update(
        self,
        ts: float,
        *,
        soc: float | None,
        kw: float | None,
        charging: bool,
        pack_kwh: float,
        efficiency: float = 0.9,
    ) -> float | None:
        """The level to use now."""
        # A time still to come was saved while the clock was ahead: count from now.
        self.changed_at = min(self.changed_at, ts)
        self.seen_at = min(self.seen_at, ts)
        self._add_energy(ts)
        power = _finite(kw)
        self.last_kw = max(power, 0.0) if charging and power is not None else 0.0
        self.last_ts = ts
        if soc is not None and _level(soc) is None:
            self.carried = False
            return None
        if soc is not None:
            return self._reading(ts, soc, pack_kwh, efficiency)
        return self._blind(ts, pack_kwh, efficiency)

    def _add_energy(self, ts: float) -> None:
        """Energy from the power seen on the last call, held until this one."""
        if self.last_ts is None or not 0 < ts - self.last_ts <= GAP_S:
            return
        self.kwh += self.last_kw * (ts - self.last_ts) / 3600

    def _lift(self, pack_kwh: float, efficiency: float) -> float | None:
        """Points the energy put in would add, or None when it cannot be known."""
        if not isfinite(pack_kwh) or pack_kwh <= 0:
            return None
        share = clamp(efficiency, 0.0, 1.0) if isfinite(efficiency) else 0.0
        return self.kwh * share / pack_kwh * 100

    def _carry(self, reading: float, lift: float) -> float:
        self.carried = True
        return min(reading + lift, 100.0, reading + MAX_LIFT)

    def _reading(
        self, ts: float, soc: float, pack_kwh: float, efficiency: float
    ) -> float:
        self.seen_at = ts
        if self.last is None or soc != self.last:
            self.last, self.changed_at = soc, ts
            self.kwh, self.carried = 0.0, False
            return soc
        lift = self._lift(pack_kwh, efficiency)
        if lift is None or lift < STUCK_LIFT or ts - self.changed_at < STUCK_S:
            self.carried = False
            return soc
        return self._carry(soc, lift)

    def _blind(self, ts: float, pack_kwh: float, efficiency: float) -> float | None:
        last = self.last
        if last is None or ts - self.seen_at > BLIND_S:
            self.carried = False
            return None
        lift = self._lift(pack_kwh, efficiency)
        if lift is None:
            self.carried = False
            return None
        return self._carry(last, lift)

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "last": self.last,
            "changed_at": self.changed_at,
            "seen_at": self.seen_at,
            "kwh": self.kwh,
        }

    def load(self, data: Any) -> None:
        """Restore saved state, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        self.last = _level(data.get("last"))
        if self.last is None:
            return
        self.changed_at = saved_number(data.get("changed_at"), 0.0)
        self.seen_at = saved_number(data.get("seen_at"), 0.0)
        self.kwh = max(saved_number(data.get("kwh"), 0.0), 0.0)


@dataclass
class DepartLearner:
    """Learns when the car usually drives off on each day of the week."""

    days: dict[int, list[int]] = field(default_factory=dict)
    counted: date | None = None  # the day whose first leaving is already kept
    home: bool | None = field(default=None, repr=False)
    home_since: datetime | None = field(default=None, repr=False)

    def update(self, when: datetime, home: bool | None) -> None:
        """One tick: local time and whether the car is home."""
        if home is None:
            return
        if home:
            if self.home is not True:
                self.home_since = when
            self.home = True
            return
        since = self.home_since
        if self.home and since is not None and when - since >= HOME_FOR:
            self._left(when)
        self.home, self.home_since = False, None

    def _left(self, when: datetime) -> None:
        minute = when.hour * 60 + when.minute
        if not EARLIEST <= minute < LATEST or self.counted == when.date():
            return
        self.counted = when.date()
        kept = self.days.setdefault(when.weekday(), [])
        kept.append(minute)
        del kept[:-KEEP]

    def samples(self, weekday: int) -> int:
        """How many leavings are kept for this weekday (0 is Monday)."""
        return len(self.days.get(weekday, []))

    def usual(self, weekday: int) -> time | None:
        """A time the car should be ready by on this weekday, or None."""
        kept = sorted(self.days.get(weekday, []))
        if len(kept) < MIN_SAMPLES:
            return None
        # The earliest may be a one-off, so the second earliest is used.
        minute = kept[1] - MARGIN
        minute -= minute % STEP
        return time(minute // 60, minute % 60)

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "days": {str(day): list(kept) for day, kept in self.days.items()},
            "counted": self.counted.isoformat() if self.counted else None,
        }

    def load(self, data: Any) -> None:
        """Restore saved state, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        days = data.get("days")
        if isinstance(days, dict):
            self.days = {}
            for key, kept in days.items():
                day = _weekday(key)
                if day is not None and isinstance(kept, list):
                    minutes = [m for m in map(_minute, kept) if m is not None]
                    if minutes:
                        self.days[day] = minutes[-KEEP:]
        counted = data.get("counted")
        try:
            self.counted = date.fromisoformat(counted) if counted else None
        except (TypeError, ValueError):
            self.counted = None


def _weekday(value: Any) -> int | None:
    try:
        day = int(value)
    except (TypeError, ValueError):
        return None
    return day if 0 <= day <= 6 else None


def _minute(value: Any) -> int | None:
    number = saved_number(value, -1.0)
    if number != int(number) or not EARLIEST <= number < LATEST:
        return None
    return int(number)


def _floor(moment: datetime) -> datetime:
    """Round down to whole STEP minutes."""
    spare = timedelta(
        minutes=moment.minute % STEP,
        seconds=moment.second,
        microseconds=moment.microsecond,
    )
    return moment - spare


def _ceil(moment: datetime) -> datetime:
    """Round up to whole STEP minutes."""
    down = _floor(moment)
    return down if down == moment else down + timedelta(minutes=STEP)


def _apart(a: time, b: time | None) -> bool:
    """True when two times of day are MOVE or more apart, or one is unknown."""
    if b is None:
        return True
    gap = abs((a.hour * 60 + a.minute) - (b.hour * 60 + b.minute)) % 1440
    return timedelta(minutes=min(gap, 1440 - gap)) >= MOVE


def _local(moment: datetime, now: datetime) -> datetime:
    """The moment on the same clock as now."""
    if moment.tzinfo is None or now.tzinfo is None:
        return moment
    return moment.astimezone(now.tzinfo)


@dataclass
class TimerWriter:
    """Picks when to write a charge window into a car that keeps its own timer."""

    sent_at: float = float("-inf")

    baseline: tuple[time, time] | None = None
    hands_off: bool = False

    def observe(self, current: tuple[time, time]) -> bool:
        """A changed pair belongs to the owner until unplug or leaving Smart."""
        if self.baseline is None:
            self.baseline = current
        elif current != self.baseline:
            self.hands_off = True
        return not self.hands_off

    def release(self) -> None:
        """Allow a fresh timer decision for the next session."""
        self.baseline = None
        self.hands_off = False

    def retry(self, ts: float, wait: float) -> None:
        """A refused write is not a confirmed half-hour timer update."""
        self.sent_at = ts + wait - EVERY_S

    def decide(
        self,
        ts: float,
        *,
        window: tuple[datetime, datetime] | None,
        now: datetime,
        current: tuple[time | None, time | None],
        booked: bool = False,
    ) -> tuple[time, time] | None:
        """The (start, end) times to write now, or None."""
        if window is None or any(
            (moment.tzinfo is None) != (now.tzinfo is None) for moment in window
        ):
            return None
        start, end = (_local(moment, now) for moment in window)
        if not SHORTEST <= end - start < LONGEST:
            return None
        # Never round a purchased booking out into an unbooked interval.
        if booked:
            if start.utcoffset() != end.utcoffset():
                return None
            start, end = _ceil(start), _floor(end)
            if end - start < SHORTEST:
                return None
        else:
            start, end = _floor(start), _ceil(end)
        if now >= start - HANDS_OFF:
            return None
        times = (start.time().replace(tzinfo=None), end.time().replace(tzinfo=None))
        if not (_apart(times[0], current[0]) or _apart(times[1], current[1])):
            return None
        # A time still to come was saved while the clock was ahead: it blocks nothing.
        if 0 <= ts - self.sent_at < EVERY_S:
            return None
        self.sent_at = ts
        return times

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        result: dict[str, Any] = {
            "sent_at": self.sent_at if isfinite(self.sent_at) else None
        }
        if self.baseline:
            result["baseline"] = [value.isoformat() for value in self.baseline]
        if self.hands_off:
            result["hands_off"] = True
        return result

    def load(self, data: Any) -> None:
        """Restore saved state, ignoring anything malformed."""
        if isinstance(data, dict):
            self.sent_at = saved_number(data.get("sent_at"), float("-inf"))
            self.hands_off = data.get("hands_off") is True
            pair = data.get("baseline")
            if isinstance(pair, list | tuple) and len(pair) == 2:
                try:
                    self.baseline = (
                        time.fromisoformat(pair[0]),
                        time.fromisoformat(pair[1]),
                    )
                except (TypeError, ValueError):
                    self.baseline = None
