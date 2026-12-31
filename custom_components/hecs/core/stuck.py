# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A sensor that keeps reporting, but always the same number.

An honest reading can stay the same for hours: a battery at its limit, an export
limit, a heater that just runs. So a value alone is never enough. Each kind needs
evidence from somewhere else that it had to move:

- power meters: what goes into the house no longer adds up with what it uses, and
  the difference swings while one meter stands still;
- battery level: the battery's own power says a clear share of it went in or out;
- outside temperature: the weather forecast moved by several degrees.

This only warns. Nothing here is used to plan or to control.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Any

POWER_S = 2 * 3600.0  # a power meter or a battery level unchanged this long
OUTDOOR_S = 12 * 3600.0
GAP_S = 600.0  # nothing was watched for longer: start again
ZERO_KW = 0.05  # this little is no reading to judge: night, idle, held at zero

MINUTES_SEEN = 0.75  # this share of the two hours must have all the meters
SPREAD_KW = 0.6  # the least swing of the difference that counts
SPREAD_SHARE = 0.2  # and this share of the biggest power flowing
SPREAD_STEPS = 3  # and this many of the coarsest meter's steps

LIVE_S = 900.0  # every meter in use changed this lately: a fair minute to check
CLOSE_KW = 0.3  # the meters add up when the difference is within this
CLOSE_SHARE = 0.15  # or this share of the biggest power
PROOF_KEPT = 360  # fair minutes remembered
PROOF_NEEDED = 60
PROOF_SHARE = 0.9
PROOF_DAYS_S = 7 * 86400.0

LEVEL_SHARE = 0.1  # of the battery size, in or out
LEVEL_STEPS = 2  # and more than this many steps of the level
TRICKLE_KW = 0.1
TRICKLE_PER_KWH = 0.02  # a bigger battery has a bigger trickle
FULL, EMPTY = 95.0, 5.0

DEGREES = 3.0


@dataclass(frozen=True)
class Sample:
    """One sensor now. No value means it did not answer or stopped reporting."""

    id: str
    value: float | None
    step: float = 0.0  # the smallest change its text can show
    sign: int = 0  # for power: 1 brings power to the house, -1 takes it


@dataclass
class Track:
    """How long a sensor has shown its value."""

    value: float
    since: float
    seen: float
    step: float = 0.0  # the smallest change it was seen to make, or can show

    def age(self) -> float:
        """Seconds it has shown this value."""
        return self.seen - self.since


@dataclass(frozen=True)
class Found:
    """A sensor, or several, that look stuck."""

    since: float
    values: tuple[tuple[str, float], ...]  # (sensor id, the value it shows)
    moved: float = 0.0  # kWh into the battery, or degrees in the forecast


def _follow(tracks: dict[str, Track], now: float, sample: Sample) -> Track | None:
    """The track of a sensor after this reading, or None when it has none."""
    value = sample.value
    old = tracks.get(sample.id)
    if value is None or not isfinite(value):
        tracks.pop(sample.id, None)
        return None
    step = max(sample.step, 0.0)
    if old is not None and 0 <= now - old.seen <= GAP_S:
        change = abs(value - old.value)
        if change <= 1e-9:
            old.seen = now
            return old
        # A meter in whole kW may still print 1.00, so its moves say more.
        step = max(sample.step, min(old.step or change, change))
    tracks[sample.id] = track = Track(value, now, now, step)
    return track


def _spread(values: Sequence[float]) -> float:
    """From the low tenth to the high tenth, so a short spike does not count."""
    ordered = sorted(values)
    cut = len(ordered) // 10
    return ordered[-1 - cut] - ordered[cut]


class Watch:
    """Fed once a tick. Keeps what it needs to tell a stuck sensor from a steady one."""

    def __init__(self) -> None:
        """Start knowing nothing."""
        self.power_tracks: dict[str, Track] = {}
        self.minutes: deque[tuple[int, float, float]] = deque()  # (minute, gap, flow)
        self._minute: tuple[int, list[float], list[float]] | None = None
        # A minute counts later, once its meters are seen not to have frozen there.
        self._fair: deque[tuple[float, bool, list[Track]]] = deque()
        self.proof: deque[bool] = deque(maxlen=PROOF_KEPT)
        self.proven_at: float | None = None  # when the meters last added up
        self.power_stuck: dict[str, float] = {}  # sensor id to the start of its value
        self.level: dict[str, Track] = {}
        self.battery: dict[str, Track] = {}
        self.moved_kwh = 0.0
        self._level_at: float | None = None
        self.level_stuck = False
        self.outdoor: dict[str, Track] = {}
        self.forecast_range: tuple[float, float] | None = None
        self.outdoor_stuck = False

    # ----------------------------------------------------------- power meters

    def power(
        self, now: float, samples: Sequence[Sample], complete: bool
    ) -> Found | None:
        """Judge the power meters.

        `complete` says that the samples are every flow of the house, and that the
        house itself is measured, not worked out from the others.
        """
        for gone in set(self.power_tracks) - {s.id for s in samples}:
            del self.power_tracks[gone]
        tracks = {
            s.id: (s, track)
            for s in samples
            if (track := _follow(self.power_tracks, now, s)) is not None
        }
        for key, since in list(self.power_stuck.items()):
            if key not in tracks or tracks[key][1].since > since:
                del self.power_stuck[key]
        if complete and samples and len(tracks) == len(samples):
            self._balance(now, list(tracks.values()))
        else:
            self._minute = None
        self._prove(now)
        while self.minutes and self.minutes[0][0] * 60 < now - POWER_S:
            self.minutes.popleft()
        still = {
            key: track
            for key, (_, track) in tracks.items()
            if track.age() >= POWER_S and abs(track.value) >= ZERO_KW
        }
        if (
            complete
            and still
            and self._had_to_move(now, [t for _, t in tracks.values()])
        ):
            self.power_stuck.update({k: t.since for k, t in still.items()})
        if not self.power_stuck:
            return None
        return Found(
            max(self.power_stuck.values()),
            tuple((k, self.power_tracks[k].value) for k in sorted(self.power_stuck)),
        )

    def _balance(self, now: float, tracks: list[tuple[Sample, Track]]) -> None:
        """Keep one difference and one biggest flow for each whole minute."""
        gap = sum(s.sign * t.value for s, t in tracks)
        flow = max(abs(t.value) for _, t in tracks)
        minute = int(now // 60)
        if self._minute is not None and self._minute[0] != minute:
            at, gaps, flows = self._minute
            mean, top = sum(gaps) / len(gaps), max(flows)
            self.minutes.append((at, mean, top))
            busy = [t for _, t in tracks if abs(t.value) >= ZERO_KW]
            if busy and all(t.age() < LIVE_S for t in busy):
                step = max(t.step for _, t in tracks)
                closed = abs(mean) <= max(CLOSE_KW, CLOSE_SHARE * top, 2 * step)
                self._fair.append((now, closed, busy))
            self._minute = None
        if self._minute is None:
            self._minute = (minute, [], [])
        self._minute[1].append(gap)
        self._minute[2].append(flow)

    def _prove(self, now: float) -> None:
        """Count the fair minutes that are old enough to be sure of."""
        while self._fair and now - self._fair[0][0] >= LIVE_S:
            at, closed, busy = self._fair.popleft()
            if all(t.age() < LIVE_S for t in busy):
                self.proof.append(closed)
                self._count(at)

    def _count(self, at: float) -> None:
        if len(self.proof) < PROOF_NEEDED:
            return
        if sum(self.proof) >= PROOF_SHARE * len(self.proof):
            self.proven_at = at
        else:
            self.proven_at = None

    def _had_to_move(self, now: float, tracks: Sequence[Track]) -> bool:
        """Whether the difference swung too much for every meter to be right."""
        if self.proven_at is None or not 0 <= now - self.proven_at <= PROOF_DAYS_S:
            return False
        if len(self.minutes) < MINUTES_SEEN * POWER_S / 60:
            return False
        flows = sorted(m[2] for m in self.minutes)
        least = max(
            SPREAD_KW,
            SPREAD_SHARE * flows[len(flows) // 2],
            SPREAD_STEPS * max(t.step for t in tracks),
        )
        return _spread([m[1] for m in self.minutes]) >= least

    # ---------------------------------------------------------- battery level

    def soc(
        self,
        now: float,
        level: Sample,
        battery_kw: float | None,
        capacity_kwh: float,
    ) -> Found | None:
        """Judge the battery level. `battery_kw` is positive while charging."""
        last, self._level_at = self._level_at, now
        track = _follow(self.level, now, level)
        power = _follow(self.battery, now, Sample("battery", battery_kw))
        if track is None or track.since == now or capacity_kwh <= 0:
            self.moved_kwh, self.level_stuck = 0.0, False
            return None
        trickle = max(TRICKLE_KW, TRICKLE_PER_KWH * capacity_kwh)
        # A power that stands still itself is no evidence about the level.
        if (
            last is not None
            and power is not None
            and power.age() < POWER_S / 4
            and abs(power.value) >= trickle
        ):
            self.moved_kwh += power.value * (now - last) / 3600
        moved = self.moved_kwh
        need = LEVEL_SHARE * capacity_kwh
        steps = LEVEL_STEPS * track.step / 100 * capacity_kwh
        at_the_end = (track.value >= FULL and moved > 0) or (
            track.value <= EMPTY and moved < 0
        )
        if (
            track.age() >= POWER_S
            and abs(moved) >= need
            and abs(moved) > steps
            and not at_the_end
        ):
            self.level_stuck = True
        if not self.level_stuck:
            return None
        return Found(track.since, ((level.id, track.value),), moved)

    # ----------------------------------------------------- outside temperature

    def temperature(
        self, now: float, outdoor: Sample, forecast: float | None
    ) -> Found | None:
        """Judge the outside temperature against the weather forecast."""
        track = _follow(self.outdoor, now, outdoor)
        if track is None or track.since == now:
            self.forecast_range, self.outdoor_stuck = None, False
        if track is None:
            return None
        if forecast is not None and isfinite(forecast):
            low, high = self.forecast_range or (forecast, forecast)
            self.forecast_range = (min(low, forecast), max(high, forecast))
        if self.forecast_range is None:
            return None
        swing = self.forecast_range[1] - self.forecast_range[0]
        if track.age() >= OUTDOOR_S and swing >= max(DEGREES, DEGREES * track.step):
            self.outdoor_stuck = True
        if not self.outdoor_stuck:
            return None
        return Found(track.since, ((outdoor.id, track.value),), swing)

    # ------------------------------------------------------------------ saving

    def dump(self) -> dict[str, Any]:
        """Only the proof is kept: a stuck meter cannot earn it again after a restart."""
        return {"proven_at": self.proven_at}

    def load(self, data: Any) -> None:
        """Take back the proof. Anything damaged is left out."""
        at = data.get("proven_at") if isinstance(data, Mapping) else None
        if isinstance(at, int | float) and not isinstance(at, bool) and isfinite(at):
            self.proven_at = float(at)
