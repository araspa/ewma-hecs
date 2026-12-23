# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""House physics: how fast it warms, cools, and answers the air-con.

With the air-con off, the indoor temperature moves as

    dT/dt = k * (T_out - T_in) + g * sun

The coefficient k describes heat exchange and g describes solar gain.
Recursive least squares estimates both coefficients from observations.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import exp, expm1, isclose, isfinite, log1p, nan, sqrt
from typing import Any

from .ewma import Ewma, clamp, saved_number

FORGET = 0.998
# The battery must hold this many times the air-con's need before buying is skipped.
SPARE_BATTERY = 1.5


def _factor(k: float, hours: float) -> float:
    """Multiply the initial slope by this to get the exact change in one slot."""
    return -expm1(-k * hours) / k if k else hours


def _travel_hours(k: float, gap: float, speed: float) -> float | None:
    """Time to travel a positive gap as the initial speed decays exponentially."""
    if gap <= 0:
        return 0.0
    # At the equilibrium itself the remaining speed is zero. The target is
    # approached asymptotically, even if the midpoint speed is substantial.
    if speed <= k * gap or isclose(speed, k * gap, rel_tol=1e-12):
        return None
    hours = -log1p(-k * gap / speed) / k if k else gap / speed
    return hours if isfinite(hours) else None


def _valid_weather(t_out: float, sun: float) -> bool:
    # The weather provider allows up to 1200 W/m².
    return isfinite(t_out) and 0 <= sun <= 1.2


@dataclass
class Thermal:
    """Learned thermal behaviour of the house. Sun is 0..1 of full sun."""

    k: float = 1 / 40
    g: float = 0.3
    p: list[float] = field(default_factory=lambda: [0.001, 0.0, 0.0, 0.1])
    n: int = 0
    error: Ewma = field(default_factory=lambda: Ewma(alpha=0.02, low=0.0, high=5.0))
    # Score each prediction before updating the physics. Positive means the
    # forecast beats carrying the last thermometer reading forward.
    skill: Ewma = field(default_factory=lambda: Ewma(alpha=0.04, low=-10, high=10))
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
        if (
            not 0.2 <= hours <= 2
            or not _valid_weather(t_out, sun)
            or not isfinite(t_start)
            or not isfinite(t_end)
        ):
            return False
        y = (t_end - t_start) / hours
        if abs(y) > 3:  # a door was opened or a sensor jumped
            return False
        # Integrate k*(outside - inside) over the observation. With constant
        # weather the time average lies this far between the two readings.
        z = self.k * hours
        fraction = 0.5 + z / 12 if z < 0.001 else -1 / expm1(-z) - 1 / z
        x0, x1 = t_out - (t_start + (t_end - t_start) * fraction), sun
        p00, p01, p10, p11 = self.p
        px0, px1 = p00 * x0 + p01 * x1, p10 * x0 + p11 * x1
        denominator = FORGET + x0 * px0 + x1 * px1
        if not isfinite(denominator) or denominator <= 0:
            return False
        gain0, gain1 = px0 / denominator, px1 / denominator
        residual = y - (self.k * x0 + self.g * x1)
        if not isfinite(residual):
            return False
        predicted = t_start + self.drift(t_start, t_out, sun) * _factor(self.k, hours)
        self.skill.update(abs(t_end - t_start) - abs(t_end - predicted))
        self.error.update(abs(residual))
        self.k = clamp(self.k + gain0 * residual, 0.002, 0.5)
        self.g = clamp(self.g + gain1 * residual, 0.0, 3.0)
        # Bounding the diagonals alone can leave an indefinite covariance
        # after weeks of similar weather. Preserve symmetry and b² < a*d.
        a = clamp((p00 - gain0 * px0) / FORGET, 1e-7, 0.01)
        d = clamp((p11 - gain1 * px1) / FORGET, 1e-6, 1.0)
        bound = min(0.05, sqrt(a * d) * (1 - 1e-9))
        b = clamp((p01 - gain0 * px1) / FORGET, -bound, bound)
        self.p = [a, b, b, d]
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
        if (
            not 0.2 <= hours <= 3
            or not _valid_weather(t_out, sun)
            or not isfinite(t_start)
            or not isfinite(t_end)
        ):
            return False
        natural = self.drift(t_start, t_out, sun)
        rate = (t_end - t_start) / _factor(self.k, hours) - natural
        return (self.cool_rate if cooling else self.heat_rate).update(
            -rate if cooling else rate
        )

    def forecast(
        self,
        t_in: float,
        weather: Sequence[tuple[float, float]],
        step_h: float,
        *,
        first_step_h: float | None = None,
    ) -> list[float]:
        """End temperatures with the air-con off, or no forecast for a bad input."""
        first = step_h if first_step_h is None else first_step_h
        if (
            not isfinite(t_in)
            or not isfinite(step_h)
            or not isfinite(first)
            or min(step_h, first) <= 0
        ):
            return []
        temps = []
        for index, (t_out, sun) in enumerate(weather):
            if not _valid_weather(t_out, sun):
                return []
            hours = step_h if index else first
            t_in += self.drift(t_in, t_out, sun) * _factor(self.k, hours)
            if not isfinite(t_in):
                return []
            temps.append(t_in)
        return temps

    def coast_hours(
        self,
        t_in: float,
        limit: float,
        weather: Sequence[tuple[float, float]],
        step_h: float,
        cooling: bool,
        *,
        first_step_h: float | None = None,
    ) -> float:
        """How long the house stays comfortable after the air-con stops."""
        direction = 1 if cooling else -1
        if not isfinite(limit) or direction * (t_in - limit) > 0:
            return 0.0
        first = step_h if first_step_h is None else first_step_h
        temps = self.forecast(t_in, weather, step_h, first_step_h=first)
        elapsed = 0.0
        for index, temp in enumerate(temps):
            if direction * (temp - limit) > 0:
                speed = direction * self.drift(t_in, *weather[index])
                crossing = _travel_hours(self.k, direction * (limit - t_in), speed)
                return elapsed + (crossing or 0.0)
            elapsed += step_h if index else first
            t_in = temp
        return elapsed

    def lead_hours(
        self, t_in: float, target: float, t_out: float, sun: float, cooling: bool
    ) -> float | None:
        """Hours of running needed to reach the target; None if out of reach."""
        if not _valid_weather(t_out, sun) or not isfinite(t_in) or not isfinite(target):
            return None
        gap = t_in - target if cooling else target - t_in
        natural = self.drift(t_in, t_out, sun)
        rate = (self.cool_rate if cooling else self.heat_rate).get(2.0)
        net = rate - natural if cooling else rate + natural
        return _travel_hours(self.k, gap, net)

    @property
    def ready(self) -> bool:
        """Enough evidence to act on."""
        return self.n >= 48 and (self.skill.n < 24 or self.skill.get(0.0) > 0)

    @property
    def time_constant(self) -> float:
        """Hours for the house to close about 63% of the gap to outside."""
        return 1 / self.k

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "k": self.k,
            "g": self.g,
            "p": self.p.copy(),
            "n": self.n,
            "error": self.error.dump(),
            "skill": self.skill.dump(),
            "cool": self.cool_rate.dump(),
            "heat": self.heat_rate.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        k = saved_number(data.get("k"), nan)
        g = saved_number(data.get("g"), nan)
        n = saved_number(data.get("n"), nan)
        p = data.get("p")
        if not isinstance(p, list | tuple) or len(p) != 4:
            return
        a, b, c, d = (saved_number(v, nan) for v in p)
        if (
            0.002 <= k <= 0.5
            and 0 <= g <= 3
            and n.is_integer()
            and n >= 0
            and 1e-7 <= a <= 0.01
            and 1e-6 <= d <= 1
            and abs(b) <= 0.05
            and isclose(b, c, abs_tol=1e-12)
            and b * b < a * d
        ):
            self.k, self.g, self.n, self.p = k, g, int(n), [a, b, b, d]
        self.error.load(data.get("error"))
        self.skill.load(data.get("skill"))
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
    first_step_h: float | None = None,
) -> ClimateAdvice:
    """Pre-cool (or pre-heat) on cheap or spare power, then coast through peak.

    weather and prices are per step, starting now. stored_kwh is AC energy the home
    battery can deliver beyond what the plan needs, None when there is no battery.
    """
    word = "cool" if cooling else "heat"
    if not weather or len(weather) != len(prices):
        return ClimateAdvice("idle", "No weather forecast yet")
    if (
        not all(isfinite(v) for v in (comfort, pre_target, surplus_kw, ac_kw))
        or not all(isfinite(p) for p in prices)
        or (stored_kwh is not None and not isfinite(stored_kwh))
        or ac_kw <= 0
        or (pre_target > comfort if cooling else pre_target < comfort)
    ):
        return ClimateAdvice("idle", "Check the temperatures, power and prices")
    first = step_h if first_step_h is None else first_step_h
    temps = model.forecast(t_in, weather, step_h, first_step_h=first)
    if not temps:
        return ClimateAdvice("idle", "No reliable temperature forecast yet")
    hot_or_cold = (t_in > comfort) if cooling else (t_in < comfort)
    sunny = surplus_kw >= (ac_kw * 0.5 if running else ac_kw * 0.9)
    reached = (t_in <= pre_target) if cooling else (t_in >= pre_target)
    solar_reason = f"Spare sun can help {word} the house"
    if not model.ready:
        # Its forecasts cannot be trusted yet: only act on what is measured.
        if sunny and not reached and (hot_or_cold or running):
            return ClimateAdvice("run", solar_reason, pre_target)
        return ClimateAdvice("idle", "Still learning this house")
    if hot_or_cold and running:
        # Do not stop a running unit for possible savings while outside
        # comfort. Starting one still requires the usual sun or price test.
        return ClimateAdvice(
            "run", f"Outside the comfort limit, keep {word}ing", pre_target
        )
    breach = next(
        (
            i
            for i, t in enumerate(temps)
            if ((t > comfort) if cooling else (t < comfort))
        ),
        None,
    )
    if breach is None:
        if hot_or_cold:
            return ClimateAdvice("idle", "The house should return to comfort by itself")
        return ClimateAdvice("idle", "The house stays comfortable by itself")
    # A quarter-degree band stops it hunting around the target.
    nearly = (t_in <= pre_target + 0.25) if cooling else (t_in >= pre_target - 0.25)
    if reached or (nearly and not running and not hot_or_cold):
        return ClimateAdvice("coast", f"Already {word}ed enough to coast")
    lead = model.lead_hours(t_in, pre_target, *weather[0], cooling)
    if lead is None:
        return ClimateAdvice(
            "idle", f"Cannot {word} to the target in the current weather"
        )
    if sunny:
        return ClimateAdvice("run", solar_reason, pre_target)
    now_price = prices[0]
    expensive = [p > now_price * 1.3 and p - now_price > 0.02 for p in prices]
    dear = next(
        (
            i
            for i in range(breach, len(temps))
            if expensive[i] and (temps[i] > comfort if cooling else temps[i] < comfort)
        ),
        None,
    )
    if dear is not None:
        need = ac_kw * max(lead, 0.5)
        if stored_kwh is not None and stored_kwh >= need * SPARE_BATTERY:
            # Running later avoids losing the early heat or cooling.
            return ClimateAdvice(
                "idle",
                f"The battery covers the dear period, so no need to {word} early",
            )
        # After h hours only exp(-k*h) of a temperature difference remains.
        # With the same efficiency now and later, even perfect load shifting
        # cannot repay the purchase if this upper bound misses today's price.
        delay = first + (dear - 1) * step_h
        avoided = max(prices[dear:]) * exp(-model.k * delay)
        if not hot_or_cold and not running and now_price > 0 and avoided <= now_price:
            return ClimateAdvice(
                "idle", f"Too little {word}ing would last until the higher price"
            )
        # Cheap power ends at the start of the costly interval, even when
        # the room would first cross its limit several slots into it.
        while dear > 1 and expensive[dear - 1]:
            dear -= 1
        hours_left = first + (dear - 1) * step_h
        if hours_left <= lead + 0.5:
            return ClimateAdvice(
                "run", f"Pre-{word}ing now while power is cheaper", pre_target
            )
        return ClimateAdvice("idle", f"Pre-{word}ing starts closer to the dear period")
    return ClimateAdvice("idle", "No cheaper time to run than when it is needed")
