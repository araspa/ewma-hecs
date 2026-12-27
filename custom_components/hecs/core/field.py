# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Five-minute paired comparison of measured power and pre-recorded decisions.

Only the counterfactual battery moves. Household demand, sunlight and tariffs
are those observed after making each decision. Do not use this as a meter.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Any

from .battery import BatterySpec
from .ledger import Snapshot
from .planner import CHARGE, EXPORT, HOLD, SELF_USE, Limits, Slot, step

WINDOW = 300
MAX_GAP = 90
KEEP = 30
ACTIONS = (CHARGE, EXPORT, HOLD, SELF_USE)


@dataclass(frozen=True)
class Decision:
    """A snapshot and the decision that applies *after* it was taken."""

    meter: Snapshot
    action: str
    kw: float
    spec: BatterySpec
    limits: Limits
    replacement: float
    independent_load: bool

    @property
    def valid(self) -> bool:
        """Reject unavailable readings, invalid units and unsupported decisions."""
        m, s, rules = self.meter, self.spec, self.limits
        return (
            self.action in ACTIONS
            and m.soc is not None
            and 0 <= m.soc <= 100
            and all(
                isfinite(v) and v >= 0
                for v in (
                    self.kw,
                    m.ts,
                    m.load,
                    m.pv,
                    m.grid_in,
                    m.grid_out,
                    m.batt_in,
                    m.batt_out,
                    rules.wear,
                    rules.export_kw,
                    rules.import_kw,
                    self.replacement,
                    s.capacity,
                    s.max_charge,
                    s.max_discharge,
                )
            )
            and isfinite(m.price_in)
            and isfinite(m.price_out)
            and 0 < s.round_trip <= 1
            and s.capacity > 0
            and 0 <= s.min_soc < s.max_soc <= 100
            and 0 <= rules.reserve_soc <= 100
            and 0 <= rules.storm_soc <= 100
            and not rules.peak_cost
            and (self.action != EXPORT or rules.allow_export)
        )


@dataclass
class Totals:
    """Additive quantities, so dropping the oldest day never changes another."""

    matched: int = 0
    rejected: int = 0
    paid: float = 0.0
    simulated: float = 0.0
    credit: float = 0.0
    wear: float = 0.0
    balance_error: float = 0.0
    independent: int = 0
    battery_error: float = 0.0
    bought: float = 0.0
    sold: float = 0.0
    model_import: float = 0.0
    model_export: float = 0.0
    lost_solar: float = 0.0
    overlap: float = 0.0
    first: int = 0
    last: int = 0

    def add(self, other: Totals) -> None:
        """Combine disjoint intervals, retaining the observed time bounds."""
        for name in self.__dataclass_fields__:
            if name not in ("first", "last"):
                setattr(self, name, getattr(self, name) + getattr(other, name))
        if other.first and (not self.first or other.first < self.first):
            self.first = other.first
        self.last = max(self.last, other.last)

    @property
    def advantage(self) -> float | None:
        """Compare imports net of export, replacement energy and marginal wear."""
        if not self.matched:
            return None
        return self.paid - self.simulated + self.credit - self.wear

    @classmethod
    def restore(cls, raw: Any) -> Totals | None:
        """A damaged record cannot count as evidence."""
        if not isinstance(raw, dict) or raw.keys() != cls.__dataclass_fields__.keys():
            return None
        for key, v in raw.items():
            if type(v) not in (float, int) or not -1e12 < v < 1e12:
                return None
            if (
                key not in {"paid", "simulated", "credit", "battery_error", "wear"}
                and v < 0
            ):
                return None
        r = cls(**raw)
        if any(
            type(v) is not int
            for v in (r.matched, r.independent, r.rejected, r.first, r.last)
        ):
            return None
        if r.matched + r.rejected > 300 or r.independent > r.matched:
            return None
        if not r.matched:
            return r if r == cls(rejected=r.rejected) else None
        if (
            not r.first
            or r.last - r.first < r.matched * WINDOW
            or r.last - r.first > 25 * 3600
        ):
            return None
        return r


@dataclass
class FieldTrial:
    """Follow a virtual battery until midnight or a broken chain of evidence."""

    days: dict[str, Totals] = field(default_factory=dict)
    status: str = "Waiting for a complete five-minute interval"
    _prev: Decision | None = None
    _energy: float | None = None
    _pending: Totals = field(default_factory=Totals)
    _start: int | None = None
    _refill: float = 0.0
    _earlier_grid: float = 0.0
    _top_up: float = 0.0
    _derived: bool = False
    _latest: int = 0

    def dump(self) -> dict[str, Any]:
        """Never persist a partially observed interval or a command."""
        return {"version": 1, "days": {k: asdict(v) for k, v in self.days.items()}}

    def load(self, raw: Any) -> None:
        """Keep completed windows only. Start a fresh chain after a restart."""
        if (
            not isinstance(raw, dict)
            or raw.get("version") != 1
            or not isinstance(raw.get("days"), dict)
        ):
            return
        for key, val in raw["days"].items():
            if not isinstance(key, str):
                continue
            try:
                if date.fromisoformat(key).isoformat() != key:
                    continue
            except ValueError:
                continue
            day = Totals.restore(val)
            if day and day.last < 32_503_680_000:
                self.days[key] = day
        self.days = {k: self.days[k] for k in sorted(self.days)[-KEEP:]}

    def total(self) -> Totals:
        """Return the last month of matched observations."""
        t = Totals()
        for d in self.days.values():
            t.add(d)
        return t

    def _break(self, reason: str) -> None:
        self._prev = None
        self._energy = None
        self._start = None
        self._pending = Totals()
        self._earlier_grid = self._top_up = 0.0
        self._derived = False
        self.status = reason

    def observe(
        self,
        now: float,
        current: Decision | None,
        local: Callable[[float], datetime],
        reason: str = "Missing or stale readings",
    ) -> None:
        """Split the last sample at the clock boundary, without backfilling gaps."""
        today = local(now).date()
        cutoff = (today - timedelta(days=KEEP - 1)).isoformat()
        for key in list(self.days):
            if not cutoff <= key <= today.isoformat():
                del self.days[key]
        prev = self._prev
        if current is None or not current.valid or current.meter.ts != now:
            if prev is not None:
                self._reject(prev.meter.ts, now, local)
            self._break(reason)
            return
        if prev is not None:
            stamp = prev.meter.ts
            if now < stamp or now - stamp > MAX_GAP or current.spec != prev.spec:
                self._reject(stamp, now, local)
                self._break("Gap, clock change or battery model change")
            elif now > stamp:
                self._advance(prev, current, local)
        self._prev = current

    def _reject(
        self, start: float, end: float, local: Callable[[float], datetime]
    ) -> None:
        # Count a bucket at most once. Long outages are bounded by retention.
        for t in range(
            max(
                int(start) // WINDOW * WINDOW,
                int(end) // WINDOW * WINDOW - KEEP * 86400,
            ),
            int(end) + 1,
            WINDOW,
        ):
            if t >= end or t < self._latest:
                continue
            key = local(t).date()
            if key < local(end).date() - timedelta(days=KEEP - 1):
                continue
            day = self.days.setdefault(key.isoformat(), Totals())
            if t < day.last:
                continue
            day.rejected += 1
            self._latest = t + WINDOW

    def _advance(
        self, prev: Decision, current: Decision, local: Callable[[float], datetime]
    ) -> None:
        m, s = prev.meter, prev.spec
        start, end = m.ts, current.meter.ts
        before, after = m.soc, current.meter.soc
        if before is None or after is None:
            return
        while start < end:
            t = int(start) // WINDOW * WINDOW
            until = min(end, t + WINDOW)
            when = local(t)
            key = when.date().isoformat()
            day = self.days.setdefault(key, Totals())
            if t < max(self._latest, day.last):
                start = until
                continue
            if self._start is None and start != t:
                self._reject(start, until, local)
                start = until
                continue
            if self._start is None:
                self._start = t
            slope = (after - before) / (end - m.ts)
            if self._energy is None or (
                start == t and when.hour == 0 and when.minute == 0
            ):
                self._energy = (before + slope * (start - m.ts)) * s.capacity / 100
                self._refill = prev.replacement / s.one_way
                self._earlier_grid = 0
            duration = until - start
            self._derived |= not (prev.independent_load and current.independent_load)
            # Prices change at the clock edge, but the earlier action and
            # power reading remain in force until the next observation.
            applied = prev
            if start > m.ts:
                applied = replace(
                    prev,
                    meter=replace(
                        m,
                        price_in=current.meter.price_in,
                        price_out=current.meter.price_out,
                    ),
                )
            share = duration / (end - m.ts)
            self._part(
                applied,
                when,
                duration / 3600,
                slope * duration * s.capacity / 100,
                None if current.meter.bought is None else current.meter.bought * share,
                None if current.meter.sold is None else current.meter.sold * share,
            )
            if until == t + WINDOW:
                p = self._pending
                p.first, p.last, p.matched = t, t + WINDOW, 1
                p.independent = int(not self._derived)
                self._derived = False
                day.add(p)
                self._latest = t + WINDOW
                self._pending = Totals()
                self._earlier_grid += self._top_up
                self._top_up = 0.0
                self._start = None
                self.status = "Observing measured power, modelled battery"
            start = until

    def _part(
        self,
        d: Decision,
        when: datetime,
        hours: float,
        actual_change: float,
        bought: float | None = None,
        sold: float | None = None,
    ) -> None:
        m, s, p = d.meter, d.spec, self._pending
        energy = self._energy
        if energy is None:
            return
        limits = replace(
            d.limits, reserve_soc=max(d.limits.reserve_soc, d.limits.storm_soc)
        )
        slot = Slot(when, hours, m.pv * hours, m.load * hours, m.price_in, m.price_out)
        fraction = 0.0
        if d.action == CHARGE:
            capped = replace(s, max_charge=min(s.max_charge, d.kw))
            fraction = capped.charge_room(energy, hours) / max(
                1e-12, s.charge_room(energy, hours)
            )
        new, gi, go, charged, out = step(
            slot, 0.0, energy, d.action, fraction, s, limits
        )
        self._energy = new
        # What was really paid follows the meter's own counters where there are any.
        bought = m.grid_in * hours if bought is None else bought
        sold = m.grid_out * hours if sold is None else sold
        p.paid += bought * m.price_in - sold * m.price_out
        p.simulated += gi * m.price_in - go * m.price_out
        p.credit += (new - energy - actual_change) * self._refill
        p.wear += (out - m.batt_out * hours) * limits.wear
        p.bought += bought
        p.sold += sold
        p.model_import += gi
        p.model_export += go
        p.balance_error += (
            abs(m.pv + m.grid_in + m.batt_out - m.load - m.batt_in - m.grid_out) * hours
        )
        p.battery_error += (
            actual_change - (m.batt_in * s.one_way - m.batt_out / s.one_way) * hours
        )
        # Screen for earlier simultaneous grid import and charging followed by
        # later exported solar. Do not treat it as certain displacement or cash.
        self._top_up += min(m.grid_in, m.batt_in) * hours
        solar_export = min(m.grid_out, max(m.pv - m.load, 0.0)) * hours
        possible = min(self._earlier_grid, solar_export)
        self._earlier_grid -= possible
        p.overlap += possible
        p.lost_solar += max(0.0, slot.pv - slot.load - go - charged)
