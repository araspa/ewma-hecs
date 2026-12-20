# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""House physics: how fast it warms, cools, and answers the air-con.

With the air-con off, the indoor temperature moves as

    dT/dt = k * (T_out - T_in) + g * sun

k is how leaky the house is and g is how much the sun heats it. Newton cooling
alone explained about a fifth of one real house; adding the sun term explained
more than half, so both are fitted, by recursive least squares.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .ewma import Ewma, clamp

FORGET = 0.998
# The battery must hold this many times the air-con's need before buying is skipped.
SPARE_BATTERY = 1.5


@dataclass
class Thermal:
    """Learned thermal behaviour of the house. Sun is 0..1 of full sun."""

    k: float = 1 / 40
    g: float = 0.3
    p: list[float] = field(default_factory=lambda: [0.001, 0.0, 0.0, 0.1])
    n: int = 0
    error: Ewma = field(default_factory=lambda: Ewma(alpha=0.02, low=0.0, high=5.0))
    cool_rate: Ewma = field(
        default_factory=lambda: Ewma(alpha=0.15, low=0.2, high=10.0)
    )
    heat_rate: Ewma = field(
        default_factory=lambda: Ewma(alpha=0.15, low=0.2, high=10.0)
    )

    def drift(self, t_in: float, t_out: float, sun: float) -> float:
        """Degrees per hour with the air-con off."""
        return self.k * (t_out - t_in) + self.g * sun

    def learn_idle(
        self, t_start: float, t_end: float, t_out: float, sun: float, hours: float
    ) -> bool:
        """Learn from a stretch with the air-con off."""
        if not 0.2 <= hours <= 2:
            return False
        y = (t_end - t_start) / hours
        if abs(y) > 3:  # a door was opened or a sensor jumped
            return False
        x0, x1 = t_out - (t_start + t_end) / 2, sun
        p00, p01, p10, p11 = self.p
        px0, px1 = p00 * x0 + p01 * x1, p10 * x0 + p11 * x1
        denominator = FORGET + x0 * px0 + x1 * px1
        gain0, gain1 = px0 / denominator, px1 / denominator
        residual = y - (self.k * x0 + self.g * x1)
        self.error.update(abs(residual))
        self.k = clamp(self.k + gain0 * residual, 0.002, 0.5)
        self.g = clamp(self.g + gain1 * residual, 0.0, 3.0)
        updated = (
            (p00 - gain0 * px0) / FORGET,
            (p01 - gain0 * px1) / FORGET,
            (p10 - gain1 * px0) / FORGET,
            (p11 - gain1 * px1) / FORGET,
        )
        # Keep the estimator from winding up through weeks of sameness.
        self.p = [
            clamp(updated[0], 1e-7, 0.01),
            clamp(updated[1], -0.05, 0.05),
            clamp(updated[2], -0.05, 0.05),
            clamp(updated[3], 1e-6, 1.0),
        ]
        self.n += 1
        return True

    def learn_active(
        self,
        t_start: float,
        t_end: float,
        t_out: float,
        sun: float,
        hours: float,
        cooling: bool,
    ) -> bool:
        """Learn how fast the air-con moves the house, net of the weather."""
        if not 0.2 <= hours <= 3:
            return False
        natural = self.drift((t_start + t_end) / 2, t_out, sun)
        rate = (t_end - t_start) / hours - natural
        return (self.cool_rate if cooling else self.heat_rate).update(
            -rate if cooling else rate
        )

    def forecast(
        self, t_in: float, weather: Sequence[tuple[float, float]], step_h: float
    ) -> list[float]:
        """Indoor temperature with the air-con off, one value per step."""
        temps = []
        for t_out, sun in weather:
            t_in += self.drift(t_in, t_out, sun) * step_h
            temps.append(t_in)
        return temps

    def coast_hours(
        self,
        t_in: float,
        limit: float,
        weather: Sequence[tuple[float, float]],
        step_h: float,
        cooling: bool,
    ) -> float:
        """How long the house stays comfortable after the air-con stops."""
        for index, temp in enumerate(self.forecast(t_in, weather, step_h)):
            if (temp > limit) if cooling else (temp < limit):
                return index * step_h
        return len(weather) * step_h

    def lead_hours(
        self, t_in: float, target: float, t_out: float, sun: float, cooling: bool
    ) -> float | None:
        """Hours of running needed to reach the target; None if out of reach."""
        gap = t_in - target if cooling else target - t_in
        if gap <= 0:
            return 0.0
        natural = self.drift((t_in + target) / 2, t_out, sun)
        rate = (self.cool_rate if cooling else self.heat_rate).get(2.0)
        net = rate - natural if cooling else rate + natural
        if net < 0.2:
            return None
        return gap / net

    @property
    def ready(self) -> bool:
        """Enough evidence to act on."""
        return self.n >= 48

    @property
    def time_constant(self) -> float:
        """Hours for the house to close about 63% of the gap to outside."""
        return 1 / self.k

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "k": self.k,
            "g": self.g,
            "p": self.p,
            "n": self.n,
            "error": self.error.dump(),
            "cool": self.cool_rate.dump(),
            "heat": self.heat_rate.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        try:
            k, g, n = float(data["k"]), float(data["g"]), int(data["n"])
            p = [float(v) for v in data["p"]]
        except (KeyError, TypeError, ValueError):
            return
        if 0.002 <= k <= 0.5 and 0 <= g <= 3 and len(p) == 4:
            self.k, self.g, self.n, self.p = k, g, n, p
        self.error.load(data.get("error"))
        self.cool_rate.load(data.get("cool"))
        self.heat_rate.load(data.get("heat"))


@dataclass(frozen=True)
class ClimateAdvice:
    """What to do with the air-con right now, and why."""

    action: str  # run | coast | idle
    reason: str
    target: float | None = None


def advise(
    model: Thermal,
    *,
    cooling: bool,
    t_in: float,
    comfort: float,
    pre_target: float,
    weather: Sequence[tuple[float, float]],
    prices: Sequence[float],
    surplus_kw: float,
    ac_kw: float,
    step_h: float,
    running: bool = False,
    stored_kwh: float | None = None,
) -> ClimateAdvice:
    """Pre-cool (or pre-heat) on cheap or spare power, then coast through peak.

    weather and prices are per step, starting now. stored_kwh is what the home
    battery holds beyond what the plan needs; None when there is no battery.
    """
    word = "cool" if cooling else "heat"
    if not weather or len(weather) != len(prices):
        return ClimateAdvice("idle", "No weather forecast yet")
    temps = model.forecast(t_in, weather, step_h)
    breach = next(
        (
            i
            for i, t in enumerate(temps)
            if ((t > comfort) if cooling else (t < comfort))
        ),
        None,
    )
    if not model.ready:
        # Its forecasts cannot be trusted yet: only act on what is measured.
        hot = (t_in > comfort) if cooling else (t_in < comfort)
        free = surplus_kw >= (ac_kw * 0.5 if running else ac_kw * 0.9)
        reached = (t_in <= pre_target) if cooling else (t_in >= pre_target)
        if free and not reached and (hot or running):
            return ClimateAdvice(
                "run", f"Spare sun can {word} the house for free", pre_target
            )
        return ClimateAdvice("idle", "Still learning this house")
    if breach is None:
        return ClimateAdvice("idle", "The house stays comfortable by itself")
    now_price = prices[0]
    later = max(prices[breach:], default=now_price)
    reached = (t_in <= pre_target) if cooling else (t_in >= pre_target)
    # A quarter-degree band stops it hunting around the target.
    nearly = (t_in <= pre_target + 0.25) if cooling else (t_in >= pre_target - 0.25)
    if reached or (nearly and not running):
        return ClimateAdvice("coast", f"Already {word}ed enough; coasting")
    sunny = surplus_kw >= (ac_kw * 0.5 if running else ac_kw * 0.9)
    if sunny:
        return ClimateAdvice(
            "run", f"Spare sun can {word} the house for free", pre_target
        )
    if later > now_price * 1.3 and later - now_price > 0.02:
        lead = model.lead_hours(t_in, pre_target, *weather[0], cooling)
        need = ac_kw * (2.0 if lead is None else max(lead, 0.5))
        if stored_kwh is not None and stored_kwh >= need * SPARE_BATTERY:
            # The same energy would run it later for nothing, and less would leak.
            return ClimateAdvice(
                "idle",
                f"The battery covers the dear period, so no need to {word} early",
            )
        dear = next(
            (i for i, p in enumerate(prices) if p > now_price * 1.3), len(prices)
        )
        hours_left = dear * step_h
        if lead is None or hours_left <= lead + 0.5:
            return ClimateAdvice(
                "run", f"Pre-{word}ing now while power is cheaper", pre_target
            )
        return ClimateAdvice("idle", f"Pre-{word}ing starts closer to the dear period")
    return ClimateAdvice("idle", "No cheaper time to run than when it is needed")
