# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Home battery learners: usable size, round-trip loss and real charge rate."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from math import ceil, isfinite, nan, sqrt
from statistics import median, stdev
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
    # Measured charge limit in kW for each 5% of charge, lowest first. 0 is unknown.
    taper: tuple[float, ...] = ()

    @property
    def one_way(self) -> float:
        """Efficiency of charging, or of discharging."""
        return one_way(self.round_trip)

    def charge_limit(self, energy: float) -> float:
        """The most the battery takes, in kW, when it holds this much energy."""
        if not self.taper or self.capacity <= 0:
            return self.max_charge
        share = clamp(energy / self.capacity, 0.0, 1.0)
        bucket = min(int(share * len(self.taper)), len(self.taper) - 1)
        seen = self.taper[bucket]
        return min(self.max_charge, seen) if seen > 0 else self.max_charge

    def charge_room(self, energy: float, hours: float) -> float:
        """The most kWh the battery can be given in this long, slowing as it fills.

        The limit at the start of the time is not enough: a battery at 74% that
        slows at 75% takes far less over half an hour than its full speed.
        """
        if not self.taper or self.capacity <= 0 or hours <= 0:
            return self.max_charge * max(hours, 0.0)
        eff = self.one_way
        count = len(self.taper)
        width = self.capacity / count
        level = clamp(energy, 0.0, self.capacity)
        given, left = 0.0, hours
        for _ in range(count + 1):
            bucket = min(int(level / width + 1e-9), count - 1)
            seen = self.taper[bucket]
            rate = min(self.max_charge, seen) if seen > 0 else self.max_charge
            if rate <= 0:
                break
            need = max((bucket + 1) * width - level, 0.0) / eff  # kWh to the next 5%
            if rate * left <= need or bucket == count - 1:
                given += rate * left
                break
            given += need
            left -= need / rate
            level = (bucket + 1) * width
        return given

    def charge_start(self, energy: float, hours: float) -> float:
        """The least kWh from which this long at full speed still reaches this energy."""
        eff = self.one_way
        if not self.taper or self.capacity <= 0:
            return max(energy - self.max_charge * max(hours, 0.0) * eff, 0.0)
        # charge_room walked backwards, down through the same steps of 5%.
        count = len(self.taper)
        width = self.capacity / count
        level, left = clamp(energy, 0.0, self.capacity), max(hours, 0.0)
        while level > 1e-9 and left > 0:
            bucket = max(ceil(level / width - 1e-9) - 1, 0)
            seen = self.taper[bucket]
            rate = min(self.max_charge, seen) if seen > 0 else self.max_charge
            below = level - bucket * width
            if rate * left * eff <= below:
                return level - rate * left * eff
            left -= below / (rate * eff)
            level = bucket * width
        return max(level, 0.0)


def one_way(round_trip: float) -> float:
    """Efficiency of charging, or of discharging, from the round trip."""
    return sqrt(clamp(round_trip, 0.5, 1.0))


@dataclass(frozen=True)
class Calibration:
    """Battery estimates and the separate values safe to use in plans."""

    capacity: float
    round_trip: float
    confirmed: bool
    planning_capacity: float
    planning_round_trip: float
    confidence: str
    reason: str
    paired: bool
    discharges: int
    charges: int
    days: int
    spread_pct: float | None
    rejected: int


@dataclass(frozen=True)
class _Run:
    """A completed uninterrupted run. Positive span means charging."""

    ts: float
    span: float
    scale: float  # AC kWh normalised to a 100 percentage point change
    rate: float  # mean kW


def _consistent(runs: list[_Run]) -> tuple[list[_Run], float | None]:
    """Exclude isolated excursions and report worst retained relative deviation."""
    if not runs:
        return [], None
    centre = median(r.scale for r in runs)
    kept = [r for r in runs if abs(r.scale - centre) <= 0.10 * centre]
    if not kept:
        return [], None
    return kept, max(abs(r.scale / centre - 1) * 100 for r in kept)


def _diverse(runs: list[_Run]) -> bool:
    """Require more than repeated measurements of the same operating point."""
    spans = [abs(r.span) for r in runs]
    rates = [r.rate for r in runs]
    return max(spans) - min(spans) >= 10 or max(rates) >= 1.25 * min(rates)


@dataclass
class CapacityLearner:
    """Learn stored capacity and round-trip efficiency from ordinary battery use.

    Only completed runs survive restart. Legacy discharge-only samples can still
    inform the display but can never authorise changing the planning assumptions.
    """

    drops: list[tuple[float, float]] = field(default_factory=list)
    start_soc: float | None = None
    energy: float = 0.0
    last_ts: float | None = None
    rejected: int = 0
    _runs: list[_Run] = field(default_factory=list)
    _start_ts: float = 0
    _soc: float = 0
    _power: float = 0
    _extreme: float = 0

    def _cancel(self) -> None:
        if self.start_soc is not None:
            self.rejected += 1
        self.start_soc = None
        self.energy = 0.0

    def _finish(self, ts: float) -> bool:
        """Close at the last same-direction reading, before a turn or rest."""
        if self.start_soc is None:
            return False
        span = self._soc - self.start_soc
        self.start_soc = None
        if abs(span) < 20 or span * self._power <= 0 or ts <= self._start_ts:
            return False
        scale = self.energy * 100 / abs(span)
        rate = self.energy * 3600 / (ts - self._start_ts)
        if not 0 < scale <= 1000 or not 0 < rate <= 250:
            self.rejected += 1
            return False
        self._runs = [*self._runs[-59:], _Run(ts, span, scale, rate)]
        if span < 0:
            self.drops = [*self.drops[-29:], (-span, scale)]
            return True
        return False

    def update(
        self,
        ts: float,
        soc: float | None,
        charge_kw: float | None,
        discharge_kw: float | None,
    ) -> bool:
        """Feed a simultaneous meter sample. Return True on a completed discharge."""
        previous = self.last_ts
        if not isfinite(ts) or ts < 0 or (previous is not None and ts <= previous):
            self._cancel()
            return False
        # A missing sample also advances the age of earlier evidence.
        self.last_ts = ts
        if (
            soc is None
            or not 0 <= soc <= 100
            or charge_kw is None
            or not 0 <= charge_kw <= 250
            or discharge_kw is None
            or not 0 <= discharge_kw <= 250
            or min(charge_kw, discharge_kw) > 0.05
        ):
            self._cancel()
            return False
        if previous is None or ts - previous > 180:
            self._cancel()
        power = charge_kw - discharge_kw
        counted = False
        if self.start_soc is not None and previous is not None:
            if abs(power) < 0.05 or power * self._power <= 0:
                counted = self._finish(previous)
            else:
                elapsed = ts - previous
                direction = 1 if power > 0 else -1
                if (
                    abs(soc - self._soc) > max(4.0, elapsed / 12)
                    or direction * (self._extreme - soc) > 2
                ):
                    self._cancel()
                    return False
                self._extreme = (
                    max(soc, self._extreme) if power > 0 else min(soc, self._extreme)
                )
                self.energy += (abs(power) + abs(self._power)) * elapsed / 7200
        if self.start_soc is None and abs(power) > 0.3:
            self.start_soc = self._extreme = soc
            self._start_ts, self.energy = ts, 0.0
        self._power, self._soc = power, soc
        return counted

    def estimate(self, rated: float) -> tuple[float, bool]:
        """Legacy full-scale AC discharge estimate. Use calibration for planning."""
        deep = [kwh for fall, kwh in self.drops if fall >= 55][-10:]
        chosen = deep if len(deep) >= 3 else [kwh for _, kwh in self.drops][-10:]
        if not chosen:
            return rated, False
        value = median(chosen)
        steady = len(deep) >= 7 and stdev(deep) / sqrt(len(deep)) <= max(
            0.035 * rated, 0.3
        )
        return value, steady and 0.4 * rated <= value <= 1.2 * rated

    def calibration(self, rated: float, configured_round_trip: float) -> Calibration:
        """Compare independent charge and discharge runs on the same AC boundary."""
        newest = (
            self.last_ts
            if self.last_ts is not None
            else max((r.ts for r in self._runs), default=0.0)
        )
        recent = [
            r
            for r in self._runs
            if 0 <= newest - r.ts <= 60 * 86400 and abs(r.span) >= 40
        ]
        ins = [r for r in recent if r.span > 0]
        outs = [r for r in recent if r.span < 0]
        charged, in_spread = _consistent(
            [r for r in ins if 0.4 * rated <= r.scale <= 1.6 * rated]
        )
        discharged, out_spread = _consistent(
            [r for r in outs if 0.3 * rated <= r.scale <= 1.2 * rated]
        )
        spread = (
            max(in_spread or 0.0, out_spread or 0.0) if charged and discharged else None
        )
        rejected = len(recent) - len(charged) - len(discharged)
        days = min(
            len({int(r.ts // 86400) for r in group}) for group in (charged, discharged)
        )
        capacity = self.estimate(rated)[0]
        if not 0.3 * rated <= capacity <= 1.2 * rated:
            capacity = rated
        efficiency = configured_round_trip
        reason = "collecting"
        paired = False
        if charged and discharged:
            bought = median(r.scale for r in charged)
            supplied = median(r.scale for r in discharged)
            size = sqrt(bought * supplied)
            ratio = supplied / bought
            paired = 0.4 * rated <= size <= 1.2 * rated and 0.6 <= ratio <= 1
            if paired:
                capacity, efficiency = size, ratio
            if (
                not paired
                or len(charged) < 0.8 * len(ins)
                or len(discharged) < 0.8 * len(outs)
                or spread is None
                or spread > 6
            ):
                reason = "inconsistent"
            elif all(
                len(g) >= 7 and sum(abs(r.span) >= 55 for r in g) >= 3
                for g in (charged, discharged)
            ):
                if days < 5:
                    reason = "limited_days"
                elif not _diverse(charged) or not _diverse(discharged):
                    reason = "limited_range"
                else:
                    reason = "confirmed"
        elif rejected:
            reason = "inconsistent"
        ok = reason == "confirmed"
        confidence = (
            "high"
            if ok
            else "medium"
            if paired
            and reason != "inconsistent"
            and min(len(charged), len(discharged)) >= 3
            else "low"
        )
        return Calibration(
            capacity,
            efficiency,
            ok,
            capacity if ok else rated,
            efficiency if ok else configured_round_trip,
            confidence,
            reason,
            paired,
            len(discharged),
            len(charged),
            days,
            spread,
            self.rejected + rejected,
        )

    def dump(self) -> dict[str, Any]:
        """Persist completed measurements only."""
        return {
            "version": 2,
            "as_of": self.last_ts,
            "drops": [[a, b] for a, b in self.drops],
            "runs": [[r.ts, r.span, r.scale, r.rate] for r in self._runs],
            "rejected": self.rejected,
        }

    def load(self, data: Any) -> None:
        """Restore current runs, or only display evidence from a legacy list."""
        self.start_soc = self.last_ts = None
        self.energy = 0
        self._runs, self.drops, self.rejected = [], [], 0
        if isinstance(data, dict) and data.get("version") == 2:
            self.rejected = max(0, int(saved_number(data.get("rejected"), 0)))
            runs = data.get("runs")
            if isinstance(runs, list):
                for item in runs[-60:]:
                    if not isinstance(item, list) or len(item) != 4:
                        continue
                    ts, span, scale, rate = (saved_number(x, nan) for x in item)
                    if (
                        ts >= 0
                        and 20 <= abs(span) <= 100
                        and 0 < scale <= 1000
                        and 0 < rate <= 250
                        and (not self._runs or ts > self._runs[-1].ts)
                    ):
                        self._runs.append(_Run(ts, span, scale, rate))
            as_of = saved_number(data.get("as_of"), nan)
            if as_of >= 0 and (not self._runs or as_of >= self._runs[-1].ts):
                self.last_ts = as_of
            data = data.get("drops")
        if isinstance(data, list):
            for item in data[-30:]:
                if isinstance(item, list | tuple) and len(item) == 2:
                    fall, kwh = (saved_number(x, nan) for x in item)
                    if 20 <= fall <= 100 and 0 < kwh <= 1000:
                        self.drops.append((fall, kwh))


def round_trip(
    energy_in: float, energy_out: float, capacity: float, soc_change: float
) -> float | None:
    """Round-trip efficiency over a long period, allowing for the SoC change."""
    if (
        not all(isfinite(x) for x in (energy_in, energy_out, capacity, soc_change))
        or capacity <= 0
        or energy_in < capacity * 3
        or energy_out <= 0
    ):
        return None
    stored = capacity * soc_change / 100
    one_way = (stored + sqrt(stored * stored + 4 * energy_in * energy_out)) / (
        2 * energy_in
    )
    result = one_way * one_way
    return result if 0.6 <= result <= 1.0 else None


LEAST_MARGIN = 0.05  # of the battery: a little too much is cheaper than too little


@dataclass
class Margin:
    """Safety margin in kWh, corrected nightly by how low the battery really got.

    Raised fast when the battery ran out, trimmed slowly when it never came close,
    because buying too little costs far more than buying a little extra. It never
    goes under a small surplus.
    """

    capacity: float
    value: float = 0.0
    calm: int = 0
    since_change: int = 99
    since_raise: int = 99
    history: Ewma = field(default_factory=lambda: Ewma(alpha=0.15, low=0, high=100))

    def __post_init__(self) -> None:
        """Start with the small surplus."""
        self.value = self._limit(self.value)

    def _limit(self, value: float) -> float:
        return clamp(value, LEAST_MARGIN * self.capacity, 0.35 * self.capacity)

    def night(
        self,
        lowest: float,
        floor: float,
        clean: bool,
        dear: Sequence[float | None] | None = None,
    ) -> float:
        """Apply one night's lowest SoC. Returns the change in kWh.

        `dear` holds the levels in the hours when power was not at its cheapest, with
        None for time nobody measured. Only those say whether the battery ran out: a
        battery emptied on cheap power is the plan working. Without `dear`, as on one
        price all day, the lowest level counts whenever it was.
        """
        self.since_change += 1
        self.since_raise += 1
        self.history.update(lowest)
        short: float | None = lowest
        if dear is not None:
            short = min((level for level in dear if level is not None), default=None)
            if short is not None and None not in dear:
                lowest = short
        step = 0.0
        if short is not None and short <= floor + 2:
            step = 0.07 * self.capacity
        elif short is not None and short <= floor + 6:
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
        self.value = self._limit(old + step)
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
            self.value = self._limit(float(value))
        for key in ("calm", "since_change", "since_raise"):
            if isinstance(data.get(key), int):
                setattr(self, key, data[key])
        self.history.load(data.get("history"))
