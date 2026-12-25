# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Passive room forecasts. Never use these observations to control equipment."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite, nan
from typing import Any

from .ewma import saved_number
from .thermal import Thermal

HORIZON_S = 1800
MAX_GAP_S = 300
MIN_PAIRS = 8
# A room is only scored once its model has learned from this many windows.
SCORED_AFTER = 48


def _temperature(value: Any) -> float | None:
    t = saved_number(value, nan)
    return t if -60 <= t <= 70 else None


def _band(low: Any, high: Any) -> tuple[float, float] | None:
    cold, hot = _temperature(low), _temperature(high)
    if cold is None or hot is None or cold >= hot:
        return None
    return cold, hot


def _excess(a: float, b: float) -> float:
    """Mean positive part of a signed, linearly changing temperature excess."""
    if min(a, b) >= 0:
        return (a + b) / 2
    if max(a, b) <= 0:
        return 0.0
    return max(a, b) ** 2 / (2 * abs(b - a))


@dataclass
class _Comfort:
    band: tuple[float, float] | None = None
    hours: float = 0.0
    hot: float = 0.0
    cold: float = 0.0

    def add(self, start: float, end: float, hours: float) -> None:
        if self.band is None:
            return
        low, high = self.band
        self.hot += hours * _excess(start - high, end - high)
        self.cold += hours * _excess(low - start, low - end)
        self.hours += hours


@dataclass
class _Window:
    """One prediction fixed at issue time and weather observed since then."""

    start: float
    initial: float
    prediction: float | None
    use_model: bool
    outside_seconds: float = 0.0
    sun_seconds: float = 0.0
    can_learn: bool = True


@dataclass
class _Room:
    model: Thermal = field(default_factory=Thermal)
    comfort: _Comfort = field(default_factory=_Comfort)
    scored: int = 0
    error: float = 0.0
    baseline: float = 0.0
    last: float | None = None
    temp: float | None = None
    conditions: tuple[float, float] | None = None
    in_band_series: bool = False
    pending: _Window | None = None

    def observe(
        self,
        now: float,
        temp: float | None,
        off: bool,
        conditions: tuple[float, float] | None,
        band: tuple[float, float] | None,
    ) -> None:
        if band is not None and band != self.comfort.band:
            self.comfort = _Comfort(band)
            self.in_band_series = False
        dt = now - self.last if self.last is not None else 0.0
        if not off or not 0 <= dt <= MAX_GAP_S or temp is None:
            self.pending = None
        if temp is not None and self.temp is not None and 0 < dt <= MAX_GAP_S:
            if band and self.in_band_series:
                self.comfort.add(self.temp, temp, dt / 3600)
            if self.pending is not None:
                self._advance(self.pending, now, dt, self.temp, temp)
        self.last, self.temp, self.conditions = now, temp, conditions
        self.in_band_series = band is not None and temp is not None
        if off and temp is not None and self.pending is None:
            prediction = None
            if self.model.ready and conditions:
                forecast = self.model.forecast(temp, [conditions], HORIZON_S / 3600)
                if forecast:
                    prediction = _temperature(forecast[0])
            # Continue scoring the candidate on exactly the same windows
            # even when the unchanged temperature has been more accurate.
            use = prediction is not None and (
                self.scored < MIN_PAIRS or self.error < self.baseline
            )
            self.pending = _Window(now, temp, prediction, use)

    def _advance(
        self, window: _Window, now: float, dt: float, previous: float, temp: float
    ) -> None:
        due = window.start + HORIZON_S
        elapsed = dt - max(now - due, 0.0)
        # Weight each observed condition by the seconds for which it was
        # current. Never substitute a later weather report into a forecast.
        if self.conditions is None:
            window.can_learn = False
        else:
            window.outside_seconds += self.conditions[0] * elapsed
            window.sun_seconds += self.conditions[1] * elapsed
        if now < due:
            return
        actual = previous + (temp - previous) * (elapsed / dt)
        if window.prediction is not None:
            self.scored += 1
            self.error += abs(actual - window.prediction)
            self.baseline += abs(actual - window.initial)
        # Score before learning. A surprising endpoint must count even when
        # it is too abrupt to fit the thermal model.
        if window.can_learn:
            self.model.learn_idle(
                window.initial,
                actual,
                window.outside_seconds / HORIZON_S,
                window.sun_seconds / HORIZON_S,
                HORIZON_S / 3600,
            )
        self.pending = None

    def report(self) -> dict[str, Any]:
        w, c = self.pending, self.comfort
        source = None
        forecast = None
        if w:
            source = "model" if w.use_model else "persistence"
            forecast = w.prediction if w.use_model else w.initial
        return {
            "temperature": self.temp,
            "forecast": forecast,
            "due": w.start + HORIZON_S if w else None,
            "source": source,
            "samples": self.model.n,
            "ready": self.model.ready,
            "scored": self.scored,
            "mae": self.error / self.scored if self.scored else None,
            "persistence_mae": self.baseline / self.scored if self.scored else None,
            "skill_pct": 100 * (1 - self.error / self.baseline)
            if self.baseline > 0
            else None,
            "hot_degree_hours": c.hot if c.hours else None,
            "cold_degree_hours": c.cold if c.hours else None,
            "observed_hours": c.hours,
        }

    def dump(self) -> dict[str, Any]:
        c = self.comfort
        return {
            "model": self.model.dump(),
            "scored": self.scored,
            "error": self.error,
            "baseline": self.baseline,
            "low": c.band[0] if c.band else None,
            "high": c.band[1] if c.band else None,
            "hours": c.hours,
            "hot": c.hot,
            "cold": c.cold,
        }

    def restore(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        self.model.load(data.get("model"))
        n, error, baseline = (
            saved_number(data.get(key), nan) for key in ("scored", "error", "baseline")
        )
        # Not `ready`: a model that lost is not ready, and its errors still count.
        if (
            self.model.n >= SCORED_AFTER
            and n.is_integer()
            and 0 < n <= 10**7
            and 0 <= error <= 130 * n
            and 0 <= baseline <= 130 * n
        ):
            self.scored, self.error, self.baseline = int(n), error, baseline
        band = _band(data.get("low"), data.get("high"))
        hours, hot, cold = (
            saved_number(data.get(key), nan) for key in ("hours", "hot", "cold")
        )
        if (
            band
            and 0 < hours <= 10**7
            and 0 <= hot <= 130 * hours
            and 0 <= cold <= 130 * hours
        ):
            self.comfort = _Comfort(band, hours, hot, cold)


class RoomModels:
    """Independent learners for configured indoor temperature entities."""

    def __init__(self, ids: Sequence[str] | str | None) -> None:
        names = (ids,) if isinstance(ids, str) else ids or ()
        self.ids = tuple(dict.fromkeys(name for name in names if name))
        self._rooms = {name: _Room() for name in self.ids}

    def update(
        self,
        now: float,
        temperatures: Mapping[str, float | None],
        *,
        mode: str | None,
        t_out: float | None,
        weather: tuple[float, float] | None,
        low: float | None = None,
        high: float | None = None,
    ) -> None:
        """Observe one coordinator tick. Missing sensors break their own series."""
        stamp = saved_number(now, nan)
        outside = _temperature(t_out)
        sun = saved_number(weather[1], nan) if weather else nan
        conditions = (outside, sun) if outside is not None and 0 <= sun <= 1.2 else None
        band = _band(low, high)
        for name, room in self._rooms.items():
            if not isfinite(stamp):
                room.last = room.temp = room.pending = None
                continue
            room.observe(
                stamp,
                _temperature(temperatures.get(name)),
                mode == "off",
                conditions,
                band,
            )

    def report(self) -> dict[str, dict[str, Any]]:
        """Current forecasts, paired errors and measured comfort by sensor."""
        return {name: room.report() for name, room in self._rooms.items()}

    def dump(self) -> dict[str, Any]:
        """Persist only learned parameters and completed totals."""
        return {name: room.dump() for name, room in self._rooms.items()}

    def load(self, data: Any) -> None:
        """Discard pending windows, removed sensors and invalid saved values."""
        self._rooms = {name: _Room() for name in self.ids}
        if isinstance(data, dict):
            for name, room in self._rooms.items():
                room.restore(data.get(name))
