# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Solar forecasting: panel physics, provider blending and bias learning."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from math import exp
from typing import Any

from .ewma import Ewma, clamp

TEMP_COEFF = 0.004
DEFAULT_PR = 0.82
# Over-forecasting sun is the expensive mistake: the battery runs short at peak.
MAX_LIFT = 1.05
# Clouds that are here now say a lot about the next hour and little about tonight.
LIVE_FOR_S = 1800
LIVE_FADES_H = 2.0
LIVE_REACH_H = 8


@dataclass(frozen=True)
class SolarArray:
    """One group of panels that share a tilt and a direction."""

    name: str
    kwp: float
    tilt: float
    azimuth: float  # compass bearing: 0 north, 90 east, 180 south, 270 west


def panel_power(
    kwp: float, gti: float, t_air: float, wind_ms: float, pr: float = DEFAULT_PR
) -> float:
    """Expected AC kW from sunlight on the tilted panel (W/m2)."""
    if gti <= 0:
        return 0.0
    cell = t_air + 0.03125 * gti * (1 - min(max(wind_ms, 0.0), 12.0) * 0.025)
    derate = max(1 - TEMP_COEFF * max(cell - 25, 0.0), 0.75)
    return gti / 1000 * kwp * pr * derate


@dataclass
class ProviderSkill:
    """How far one forecast provider is usually out, and how steady it is."""

    ratio: Ewma = field(
        default_factory=lambda: Ewma(alpha=0.143, low=0.0, high=10.0, max_rise=0.2)
    )

    def score_day(self, forecast: float, actual: float, throttled: bool) -> bool:
        """Learn from one finished day. A throttled day is only a minimum."""
        if forecast < 2.0:
            return False
        ratio = clamp(actual / forecast, 0.3, 2.0)
        old = self.ratio.value
        if throttled and old is not None and ratio <= old:
            return False
        if throttled and old is None:
            return False
        far = old is not None and abs(ratio - old) > 0.15
        return self.ratio.update(ratio, alpha=0.33 if far else 0.143)

    @property
    def multiplier(self) -> float:
        """Correction applied to the raw forecast."""
        return clamp(self.ratio.get(1.0), 0.35, MAX_LIFT)

    @property
    def weight(self) -> float:
        """Closer to the truth means a bigger say in the blend."""
        ratio = max(self.ratio.get(0.8), 1e-6)
        return clamp(min(ratio, 1 / ratio), 0.3, 1.0)


@dataclass
class ShadeProfile:
    """Learns the hours when trees or walls cut the sun, by hour of day."""

    hours: list[Ewma] = field(
        default_factory=lambda: [Ewma(alpha=0.1, low=0.0, high=3.0) for _ in range(24)]
    )

    def learn(self, forecast: dict[int, float], actual: dict[int, float]) -> None:
        """Compare the shape of a finished, unthrottled day with its forecast."""
        shared = [h for h in forecast if h in actual]
        total_f = sum(forecast[h] for h in shared)
        total_a = sum(actual[h] for h in shared)
        if total_f < 2 or total_a < 1:
            return
        for hour in shared:
            share = forecast[hour] / total_f
            if share >= 0.02:
                self.hours[hour].update(clamp(actual[hour] / total_a / share, 0.0, 3.0))

    def apply(self, by_hour: dict[int, float]) -> dict[int, float]:
        """Reshape a day's forecast without changing its total."""
        total = sum(by_hour.values())
        shaped = {}
        for hour, kwh in by_hour.items():
            learner = self.hours[hour]
            trust = min(learner.n / 10, 1.0)
            factor = 1 + trust * (clamp(learner.get(1.0), 0.2, 1.8) - 1)
            shaped[hour] = kwh * factor
        new_total = sum(shaped.values())
        if total <= 0 or new_total <= 0:
            return dict(by_hour)
        return {hour: kwh * total / new_total for hour, kwh in shaped.items()}


@dataclass
class SolarModel:
    """Blends any number of providers into one corrected forecast."""

    skills: dict[str, ProviderSkill] = field(default_factory=dict)
    shade: ShadeProfile = field(default_factory=ShadeProfile)
    day_error: Ewma = field(
        default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=3.0, value=None)
    )

    recent: deque[tuple[float, float, float]] = field(
        default_factory=lambda: deque(maxlen=60)
    )

    def see(self, ts: float, made_kw: float, expected_kw: float) -> None:
        """Compare the panels with the forecast for this moment."""
        if expected_kw >= 0.3:
            self.recent.append((ts, made_kw, expected_kw))

    def live(self, ts: float, slots: dict[int, float]) -> dict[int, float]:
        """Bend the next few hours towards what the panels do right now."""
        seen = [r for r in self.recent if ts - LIVE_FOR_S <= r[0] <= ts]
        if not seen or ts - seen[0][0] < LIVE_FOR_S / 6:
            return slots
        ratio = clamp(sum(r[1] for r in seen) / sum(r[2] for r in seen), 0.1, 1.2)
        return {
            slot: kwh * (1 + (ratio - 1) * exp(-max(ahead, 0.0) / LIVE_FADES_H))
            if -0.5 < (ahead := (slot - ts) / 3600) < LIVE_REACH_H
            else kwh
            for slot, kwh in slots.items()
        }

    def skill(self, provider: str) -> ProviderSkill:
        """The scorecard for a provider, created on first use."""
        return self.skills.setdefault(provider, ProviderSkill())

    def blend(self, forecasts: dict[str, dict[int, float]]) -> dict[int, float]:
        """Merge {provider: {slot: kWh}} into one corrected {slot: kWh}.

        Bias is fixed with a multiplier first. Weighting alone is not enough: a
        provider that reads 40% low would still drag the answer down.
        """
        slots = sorted({slot for table in forecasts.values() for slot in table})
        result = {}
        for slot in slots:
            top = bottom = 0.0
            for provider, table in forecasts.items():
                if slot not in table:
                    continue
                skill = self.skill(provider)
                top += table[slot] * skill.multiplier * skill.weight
                bottom += skill.weight
            result[slot] = top / bottom if bottom else 0.0
        return result

    @property
    def relative_std(self) -> float:
        """Typical day-to-day error of the corrected forecast, as a fraction."""
        if self.day_error.n < 5:
            return 0.25
        return clamp(self.day_error.get(0.25) * 1.25, 0.05, 0.6)

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "skills": {k: v.ratio.dump() for k, v in self.skills.items()},
            "shade": [e.dump() for e in self.shade.hours],
            "day_error": self.day_error.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state. A part with the wrong shape is empty."""
        if not isinstance(data, dict):
            return
        skills, shade = data.get("skills"), data.get("shade")
        if isinstance(skills, dict):
            for key, value in skills.items():
                self.skill(key).ratio.load(value)
        if isinstance(shade, list):
            for learner, value in zip(self.shade.hours, shade, strict=False):
                learner.load(value)
        self.day_error.load(data.get("day_error"))
