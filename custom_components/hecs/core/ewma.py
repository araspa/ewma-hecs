# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exponentially weighted learners.

Every learned number in HECS is one of these. The rules come from the controller
this project grew out of, which runs a real house:

* the first few samples count as a plain average, so one odd day cannot set it;
* every sample is bounded, so a meter glitch cannot teach nonsense;
* a step in the costly direction can be capped;
* error is scored against the value held BEFORE the update, so it is honest.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite, sqrt
from typing import Any


def clamp(value: float, low: float, high: float) -> float:
    """Limit value to the range low..high."""
    return max(low, min(high, value))


def saved_number(value: Any, default: float) -> float:
    """A number read back from storage, or the default when it is not one."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    try:
        number = float(value)
    except OverflowError:  # a whole number too large to be a real reading
        return default
    return number if isfinite(number) else default


@dataclass
class Ewma:
    """A bounded moving average that also tracks its own error."""

    alpha: float = 0.15
    low: float = float("-inf")
    high: float = float("inf")
    max_drop: float = 1.0
    max_rise: float = float("inf")
    value: float | None = None
    n: int = 0
    var: float = 0.0
    err: float = 0.0
    bias: float = 0.0
    rejected: int = 0

    def update(self, sample: float, alpha: float | None = None) -> bool:
        """Learn from one sample. Returns False when the sample was rejected."""
        if not isfinite(sample) or not self.low <= sample <= self.high:
            self.rejected += 1
            return False
        if self.value is None:
            self.value, self.n = sample, 1
            return True
        weight = max(self.alpha if alpha is None else alpha, 1 / (self.n + 1))
        delta = sample - self.value
        new = self.value + weight * delta
        if self.value > 0:
            new = max(new, self.value * (1 - self.max_drop))
            if isfinite(self.max_rise):
                new = min(new, self.value * (1 + self.max_rise))
        scale = max(abs(self.value), 1e-6)
        score = max(0.2, 1 / self.n)
        self.err += score * (abs(delta) / scale - self.err)
        self.bias += score * (delta / scale - self.bias)
        self.var = (1 - weight) * (self.var + weight * delta * delta)
        self.value = new
        self.n += 1
        return True

    def get(self, default: float) -> float:
        """Return the learned value, or the default before any sample."""
        return default if self.value is None else self.value

    @property
    def std(self) -> float:
        """Spread of the samples around the average."""
        return sqrt(max(self.var, 0.0))

    @property
    def confidence(self) -> float:
        """0 to 1. Reaches 1 after 20 samples."""
        return min(self.n / 20, 1.0)

    def dump(self) -> dict[str, Any]:
        """State worth keeping across restarts."""
        keep = ("value", "n", "var", "err", "bias", "rejected")
        return {k: v for k, v in asdict(self).items() if k in keep}

    def load(self, data: dict[str, Any] | None) -> None:
        """Restore state, ignoring anything malformed or out of bounds."""
        if not isinstance(data, dict):
            return
        value = saved_number(data.get("value"), float("nan"))
        if not self.low <= value <= self.high:
            return
        self.value = value
        # A damaged count falls back on its own; the rest is still restored.
        self.n = max(1, int(saved_number(data.get("n"), 1)))
        for key in ("var", "err", "bias"):
            setattr(self, key, saved_number(data.get(key), getattr(self, key)))
        self.rejected = max(0, int(saved_number(data.get("rejected"), 0)))
