"""House load model: an hourly shape plus a heating and cooling response."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .ewma import Ewma, clamp

COOL_FROM_C = 24.0
HEAT_FROM_C = 16.0


@dataclass
class Ridge:
    """Decayed straight-line fit with a prior, for kWh per degree.

    Until the weather has varied enough the slope may not fall below its prior.
    A mild spring must not teach the model that a 40 degree day is cheap.
    """

    prior: float
    strength: float = 60.0
    decay: float = 0.98
    max_slope: float = 2.0
    s0: float = 0.0
    sx: float = 0.0
    sy: float = 0.0
    sxx: float = 0.0
    sxy: float = 0.0

    def add(self, x: float, y: float) -> None:
        """Add one day."""
        for name in ("s0", "sx", "sy", "sxx", "sxy"):
            setattr(self, name, getattr(self, name) * self.decay)
        self.s0 += 1
        self.sx += x
        self.sy += y
        self.sxx += x * x
        self.sxy += x * y

    @property
    def slope(self) -> float:
        """Learned kWh per degree-hour."""
        if self.s0 < 3:
            return self.prior
        xx = self.sxx - self.sx * self.sx / self.s0
        xy = self.sxy - self.sx * self.sy / self.s0
        slope = (xy + self.strength * self.prior) / (xx + self.strength)
        if xx < self.strength:
            slope = max(slope, self.prior)
        return clamp(slope, 0.0, self.max_slope)


def _profile() -> list[Ewma]:
    return [
        Ewma(alpha=1 / 7, low=0.0, high=40.0, max_drop=0.2, max_rise=2.0)
        for _ in range(24)
    ]


@dataclass
class LoadModel:
    """Predicts the house load without cars and flexible loads."""

    default_kwh_day: float = 18.0
    cool: Ridge = field(default_factory=lambda: Ridge(prior=0.05))
    heat: Ridge = field(default_factory=lambda: Ridge(prior=0.05))
    work: list[Ewma] = field(default_factory=_profile)
    rest: list[Ewma] = field(default_factory=_profile)
    day_error: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))

    def _table(self, rest_day: bool) -> list[Ewma]:
        return self.rest if rest_day else self.work

    def weather_kw(self, t_out: float | None) -> float:
        """Extra load expected from heating or cooling at this temperature."""
        if t_out is None:
            return 0.0
        return self.cool.slope * max(t_out - COOL_FROM_C, 0.0) + self.heat.slope * max(
            HEAT_FROM_C - t_out, 0.0
        )

    def predict(self, hour: int, rest_day: bool, t_out: float | None) -> float:
        """Expected kWh for one hour."""
        own, other = self._table(rest_day)[hour], self._table(not rest_day)[hour]
        base = own.get(other.get(self.default_kwh_day / 24))
        return base + self.weather_kw(t_out)

    def learn_day(
        self, hours: dict[int, float], temps: dict[int, float], rest_day: bool
    ) -> bool:
        """Learn from a finished day. Needs at least 20 good hours."""
        if len(hours) < 20:
            return False
        predicted = sum(self.predict(h, rest_day, temps.get(h)) for h in hours)
        actual = sum(hours.values())
        if predicted > 0.5 and self._table(rest_day)[12].n >= 3:
            self.day_error.update(abs(actual - predicted) / predicted)
        if len(temps) >= 20:
            cool = sum(max(t - COOL_FROM_C, 0.0) for t in temps.values())
            heat = sum(max(HEAT_FROM_C - t, 0.0) for t in temps.values())
            # One season at a time, so heating never explains a hot day.
            if cool >= heat:
                self.cool.add(cool, actual)
            if heat >= cool:
                self.heat.add(heat, actual)
        for hour, kwh in hours.items():
            base = max(kwh - self.weather_kw(temps.get(hour)), 0.0)
            self._table(rest_day)[hour].update(base)
        return True

    @property
    def relative_std(self) -> float:
        """Typical daily error, as a fraction."""
        if self.day_error.n < 5:
            return 0.25
        return clamp(self.day_error.get(0.2) * 1.25, 0.05, 0.6)

    @property
    def days_learned(self) -> int:
        """Finished days seen so far."""
        return self.work[12].n + self.rest[12].n

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        names = ("s0", "sx", "sy", "sxx", "sxy")
        return {
            "work": [e.dump() for e in self.work],
            "rest": [e.dump() for e in self.rest],
            "cool": [getattr(self.cool, n) for n in names],
            "heat": [getattr(self.heat, n) for n in names],
            "day_error": self.day_error.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        for key in ("work", "rest"):
            for learner, value in zip(
                getattr(self, key), data.get(key) or [], strict=False
            ):
                learner.load(value)
        for key in ("cool", "heat"):
            values = data.get(key)
            if (
                isinstance(values, list)
                and len(values) == 5
                and all(isinstance(v, int | float) for v in values)
            ):
                for name, value in zip(
                    ("s0", "sx", "sy", "sxx", "sxy"), values, strict=True
                ):
                    setattr(getattr(self, key), name, float(value))
        self.day_error.load(data.get("day_error"))
