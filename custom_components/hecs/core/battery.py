"""Home battery learners: usable size, round-trip loss and real charge rate."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isnan, nan, sqrt
from statistics import mean, stdev
from typing import Any

from .ewma import Ewma, clamp, saved_number


@dataclass(frozen=True)
class BatterySpec:
    """What the owner told us about the battery."""

    capacity: float
    max_charge: float
    max_discharge: float
    min_soc: float = 10.0
    max_soc: float = 100.0
    round_trip: float = 0.9

    @property
    def one_way(self) -> float:
        """Efficiency of charging, or of discharging."""
        return one_way(self.round_trip)


def one_way(round_trip: float) -> float:
    """Efficiency of charging, or of discharging, from the round trip."""
    return sqrt(clamp(round_trip, 0.5, 1.0))


@dataclass
class CapacityLearner:
    """Measures usable kWh from real discharges.

    Rated size is often optimistic. One 44 kWh battery measured 36 to 41 kWh.
    """

    drops: list[tuple[float, float]] = field(default_factory=list)
    start_soc: float | None = None
    energy: float = 0.0
    last_ts: float | None = None

    def update(
        self, ts: float, soc: float | None, charge_kw: float, discharge_kw: float
    ) -> bool:
        """Feed one reading. Returns True when a discharge was counted."""
        previous, self.last_ts = self.last_ts, ts
        if soc is None or previous is None or not 0 < ts - previous <= 180:
            self.start_soc = None
            return False
        if self.start_soc is None:
            if charge_kw <= 0.3 and discharge_kw > 0.3:
                self.start_soc, self.energy = soc, 0.0
            return False
        self.energy += (discharge_kw - charge_kw) * (ts - previous) / 3600
        if charge_kw <= 1.0:
            return False
        fall, energy, self.start_soc = self.start_soc - soc, self.energy, None
        if fall < 20 or energy <= 0:
            return False
        self.drops = [*self.drops[-29:], (fall, 100 * energy / fall)]
        return True

    def estimate(self, rated: float) -> tuple[float, bool]:
        """(usable kWh, confirmed). Unconfirmed means keep using the rated size."""
        deep = [kwh for fall, kwh in self.drops if fall >= 55][-10:]
        chosen = deep if len(deep) >= 3 else [kwh for _, kwh in self.drops][-10:]
        if not chosen:
            return rated, False
        value = mean(chosen)
        steady = len(deep) >= 7 and stdev(deep) / sqrt(len(deep)) <= max(
            0.035 * rated, 0.3
        )
        return value, steady and 0.4 * rated <= value <= 1.2 * rated

    def dump(self) -> list[list[float]]:
        """State worth keeping. An open discharge is dropped on restart."""
        return [[round(a, 2), round(b, 3)] for a, b in self.drops]

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if isinstance(data, list):
            pairs = [
                (saved_number(item[0], nan), saved_number(item[1], nan))
                for item in data
                if isinstance(item, list | tuple) and len(item) == 2
            ]
            self.drops = [p for p in pairs if not isnan(p[0] + p[1])][-30:]


def round_trip(
    energy_in: float, energy_out: float, capacity: float, soc_change: float
) -> float | None:
    """Round-trip efficiency over a long period, allowing for the SoC change."""
    if energy_in < capacity * 3 or energy_out <= 0:
        return None
    stored = capacity * soc_change / 100
    one_way = (stored + sqrt(stored * stored + 4 * energy_in * energy_out)) / (
        2 * energy_in
    )
    result = one_way * one_way
    return result if 0.6 <= result <= 1.0 else None


@dataclass
class Margin:
    """Safety margin in kWh, corrected nightly by how low the battery really got.

    Raised fast when the battery ran out, trimmed slowly when it never came close,
    because buying too little costs far more than buying a little extra.
    """

    capacity: float
    value: float = 0.0
    calm: int = 0
    since_change: int = 99
    since_raise: int = 99
    history: Ewma = field(default_factory=lambda: Ewma(alpha=0.15, low=0, high=100))

    def night(self, lowest: float, floor: float, clean: bool) -> float:
        """Apply one night's lowest SoC. Returns the change in kWh."""
        self.since_change += 1
        self.since_raise += 1
        self.history.update(lowest)
        step = 0.0
        if lowest <= floor + 2:
            step = 0.07 * self.capacity
        elif lowest <= floor + 6:
            step = 0.035 * self.capacity
        if step:
            self.calm = 0
            self.since_change = self.since_raise = 0
        elif clean and lowest >= floor + 15:
            self.calm += 1
            if self.calm >= 5 and self.since_change >= 7 and self.since_raise >= 14:
                step = -0.012 * self.capacity
                self.calm = self.since_change = 0
        else:
            self.calm = 0
        old = self.value
        self.value = clamp(old + step, 0.0, 0.35 * self.capacity)
        return self.value - old

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "value": self.value,
            "calm": self.calm,
            "since_change": self.since_change,
            "since_raise": self.since_raise,
            "history": self.history.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        value = data.get("value")
        if isinstance(value, int | float):
            self.value = clamp(float(value), 0.0, 0.35 * self.capacity)
        for key in ("calm", "since_change", "since_raise"):
            if isinstance(data.get(key), int):
                setattr(self, key, data[key])
        self.history.load(data.get("history"))
