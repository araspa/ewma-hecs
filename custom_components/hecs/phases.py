# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""Optional phase observations. No actuator calls or planner inputs."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from statistics import median
from typing import TYPE_CHECKING, Any

from .const import CONF_POWER
from .core.charge_observer import ChargeObserver
from .core.session import CHARGING_KW as IDLE_KW
from .devices import CHARGING_KW

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator
    from .devices import Car

MAX_AGE = 120
UNITS = {
    "current": {"A": 1.0, "mA": 0.001},
    "voltage": {"V": 1.0},
    "power": {"W": 0.001, "kW": 1.0},
}
Row = dict[str, Any]
Powers = tuple[float, ...]


def _number(raw: Any) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, str | int | float):
        return None
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        return None
    return value if isfinite(value) and abs(value) <= 1e8 else None


def _read(
    hub: HecsCoordinator, entity: Any, role: str, now: float
) -> tuple[str, float | None, int | None]:
    """Never silently convert an unreported, stale or wrong-unit value to zero."""
    if not entity:
        return "unconfigured", None, None
    if not isinstance(entity, str) or not entity.startswith("sensor."):
        return "invalid", None, None
    state = hub.hass.states.get(entity)
    if state is None:
        return "missing", None, None
    if state.attributes.get("restored") or state.state in ("unavailable", "unknown"):
        return "unavailable", None, None
    elapsed = now - state.last_reported.timestamp()
    if elapsed < -5 or elapsed > MAX_AGE:
        return "stale", None, int(elapsed) if elapsed > 0 else None
    unit = state.attributes.get("unit_of_measurement")
    value = _number(state.state)
    scale = UNITS[role].get(unit) if isinstance(unit, str) else None
    if value is None or scale is None:
        return "invalid", None, None
    value *= scale
    # Magnitude of current is not a direction. Display signed real power separately.
    if role == "current":
        value = abs(value)
    if role == "voltage" and value <= 0:
        return "invalid", None, None
    return "ok", round(value, 4), max(0, int(elapsed))


@dataclass
class PhaseEvidence:
    """A suggestion needs three separate quiet, unambiguous home charging starts."""

    history: deque[tuple[float, Powers]] = field(
        default_factory=lambda: deque(maxlen=16)
    )
    votes: deque[int] = field(default_factory=lambda: deque(maxlen=5))
    session: bool = True
    start: float | None = None
    baseline: Powers = ()
    first_kw: float = 0
    last: float | None = None
    idle: float | None = None

    stamps: Powers = ()

    def sample(self, stamps: Powers, powers: Powers, kw: float | None) -> None:
        """Use one EV report and three independent, aligned grid reports per sample."""
        if len(stamps) != 4 or kw is None or max(stamps) - min(stamps) > 35:
            self.invalidate()
            return
        if self.stamps:
            changes = [a - b for a, b in zip(stamps, self.stamps, strict=True)]
            if min(changes) < 0:
                self.invalidate()
                self.stamps = ()
                return
            if min(changes) == 0:
                return  # do not count the same report twice
        self.stamps = stamps
        self.observe(stamps[0], powers, kw)

    def invalidate(self) -> None:
        """After a gap only a new idle period can establish a baseline."""
        self.history.clear()
        self.idle = self.start = None
        self.session = True

    def observe(self, now: float, powers: Powers, kw: float | None) -> None:
        """Count at most one vote per distinct, stable home charge."""
        if self.last is not None and not 0 < now - self.last <= 75:
            self.invalidate()
        self.last = now
        if kw is None or len(powers) != 3:
            self.invalidate()
            return
        if kw <= IDLE_KW:
            self.start = None
            if self.idle is None:
                self.idle = now
            if now - self.idle >= 120:
                self.session = False
            self.history.append((now, powers))
            return
        self.idle = None
        if not self.session:
            self.session = True
            before = [(t, p) for t, p in self.history if 60 <= now - t <= 210]
            self.history.clear()
            if len(before) < 3 or before[-1][0] - before[0][0] < 45 or kw < 1:
                return
            columns = list(zip(*(p for _, p in before), strict=True))
            if any(max(c) - min(c) > 0.25 for c in columns):
                return
            self.baseline = tuple(median(c) for c in columns)
            self.first_kw = kw
            self.start = now
        if self.start is None:
            return
        if abs(kw - self.first_kw) > max(0.2, 0.1 * kw):
            self.invalidate()
            return
        if now - self.start < 90:
            return
        self.start = None
        delta = [p - b for p, b in zip(powers, self.baseline, strict=True)]
        # Grid power must increase on just one phase. Battery compensation,
        # reversed meters and other simultaneous changes are reasons to abstain.
        best = delta.index(max(delta))
        if abs(delta[best] - kw) <= max(0.35, kw * 0.18) and all(
            abs(d) <= min(0.45, kw * 0.20) for i, d in enumerate(delta) if i != best
        ):
            self.votes.append(best + 1)

    @property
    def suggestion(self) -> int | None:
        """Return a line only when all retained starts agree."""
        if len(self.votes) < 3 or len(set(self.votes)) != 1:
            return None
        return self.votes[0]


class PhaseMonitor:
    """One optional, read-only view. The configured amp limit is a display guide."""

    def __init__(self, hub: HecsCoordinator) -> None:
        self.hub = hub
        self.enabled = any(hub.options.get(f"phase_current_{p}") for p in range(1, 4))
        self.label = "Waiting for readings" if self.enabled else "Not configured"
        self.attrs: Row = {}
        self.evidence = {key: PhaseEvidence() for key in hub.cars}
        self.speeds = {key: ChargeObserver() for key in hub.cars}

    def _source(self, car: Car) -> list[Any]:
        return [
            self.hub.options.get(f"phase_{role}_{p}")
            for role in UNITS
            for p in range(1, 4)
        ] + [
            car.data.get(CONF_POWER),
            car.tracker,
            car.data.get("plugged"),
            car.data.get("soc"),
            car.control.spec.phases,
            car.data.get("supply_phase"),
        ]

    def dump(self) -> Row:
        """Keep bounded observations tied to their original sensors."""
        if not self.enabled:
            return {}
        return {
            key: {
                "source": self._source(car),
                "votes": list(self.evidence[key].votes),
                "speeds": self.speeds[key].dump(),
            }
            for key, car in self.hub.cars.items()
            if key in self.speeds
        }

    def load(self, raw: Any) -> None:
        """Discard invalid results and any learned from different sensors."""
        if not self.enabled or not isinstance(raw, dict):
            return
        for key, car in self.hub.cars.items():
            record = raw.get(key)
            if not isinstance(record, dict) or record.get("source") != self._source(
                car
            ):
                continue
            votes = record.get("votes")
            if (
                isinstance(votes, list)
                and len(votes) <= 5
                and all(type(v) is int and 1 <= v <= 3 for v in votes)
            ):
                self.evidence[key].votes.extend(votes)
            self.speeds[key].load(record.get("speeds"))

    def _phases(self, now: float) -> tuple[list[Row], Powers, Powers]:
        ids = {
            f"{role}_{p}": self.hub.options.get(f"phase_{role}_{p}")
            for p in range(1, 4)
            for role in UNITS
        }
        counts = Counter(x for x in ids.values() if isinstance(x, str))
        rows: list[Row] = []
        stamps: list[float] = []
        powers: list[float] = []
        for p in range(1, 4):
            row: Row = {"phase": p}
            for role, field_name in (
                ("current", "amps"),
                ("voltage", "volts"),
                ("power", "power_kw"),
            ):
                entity = ids[f"{role}_{p}"]
                status, value, age = _read(self.hub, entity, role, now)
                if isinstance(entity, str) and entity and counts[entity] > 1:
                    status, value, age = "invalid", None, None
                row[field_name] = value
                if role == "current":
                    row.update(status=status, age_s=age)
                elif role == "power" and value is not None and isinstance(entity, str):
                    stamps.append(self._reported(entity))
                    powers.append(value)
            rows.append(row)
        if (
            len(powers) != 3
            or any(r["status"] != "ok" for r in rows)
            or now - min(stamps) > 60
        ):
            return rows, (), ()
        return rows, tuple(powers), tuple(stamps)

    def _reported(self, entity: str) -> float:
        state = self.hub.hass.states.get(entity)
        return state.last_reported.timestamp() if state is not None else 0.0

    def _car(self, key: str, car: Car, now: float) -> tuple[Row, float]:
        state, spec = car.state, car.control.spec
        home = car.location_ok
        plugged = state.plugged if home else None
        charging = state.charging if home and state.ready else None
        power = car.data.get(CONF_POWER)
        kw: float | None = None
        observed_at = now
        if (
            home
            and plugged
            and charging is not None
            and power
            and car.can_start
            and power
            not in (self.hub.options.get(f"phase_power_{i}") for i in range(1, 4))
        ):
            status, reading, _ = _read(self.hub, power, "power", now)
            if (
                status == "ok"
                and reading is not None
                and reading >= 0
                and abs(reading - state.home_kw) < 0.001
                and (reading >= CHARGING_KW) == charging
            ):
                kw = round(state.home_kw, 4)
                observed_at = self._reported(power)
        # The charger current entity is a setpoint. It is never evidence of actual draw.
        observer = self.speeds[key]
        observer.observe(
            observed_at,
            charging=charging,
            plugged=plugged,
            home_kw=kw,
            soc=state.soc if home else None,
            amps=None,
        )
        chosen = car.data.get("supply_phase")
        phase = (
            chosen
            if spec.phases == 1 and type(chosen) is int and 1 <= chosen <= 3
            else None
        )
        return {
            "name": car.name,
            "phase": phase,
            "phases": spec.phases,
            "home_kw": kw,
            "requested_a": car.command.amps
            if home
            and plugged
            and car.command.on
            and self.hub.control
            and spec.adjustable
            else None,
            "minimum_kw": round(spec.kw(car.reference_amps), 3),
            "reason": car.command.reason[:255]
            if home
            else "No confirmed home connection",
            "typical_kw": observer.typical_kw if kw is not None else None,
            "wait_s": observer.wait_s if kw is not None else None,
            "plugged": plugged,
            "charging": charging if kw is not None else None,
        }, observed_at

    def observe(self, now: float) -> None:
        """Publish the latest observations after the controller finishes its work."""
        if not self.enabled:
            return
        rows, powers, stamps = self._phases(now)
        requested = [r for r in rows if r["status"] != "unconfigured"]
        good = [r for r in rows if r["status"] == "ok"]
        busiest = None
        if good and len(good) == len(requested):
            high = max(r["amps"] for r in good)
            leaders = [r["phase"] for r in good if r["amps"] == high]
            if len(leaders) == 1 and len(good) > 1:
                busiest = leaders[0]
            self.label = f"L{busiest} busiest" if busiest else "Monitoring"
        else:
            self.label = "Partial readings" if good else "Waiting for readings"
        limit = _number(self.hub.options.get("phase_limit"))
        control = self.hub.phase_control
        cars = {
            key: self._car(key, c, now)
            for key, c in self.hub.cars.items()
            if key in self.speeds
        }
        for key, (row, reported) in cars.items():
            evidence = self.evidence[key]
            alone = all(
                other["plugged"] is False
                or other["charging"] is False
                or self.hub.cars[k].state.home is False
                for k, (other, _) in cars.items()
                if k != key
            )
            kw = row["home_kw"]
            if row["plugged"] is False:
                kw = 0.0
            eligible = alone and row["phases"] == 1 and row["phase"] is None
            evidence.sample((reported, *stamps), powers, kw if eligible else None)
            row.update(
                samples=len(evidence.votes),
                suggested_phase=evidence.suggestion
                if row["phase"] is None and row["phases"] == 1
                else None,
            )
        self.attrs = {
            "observation_only": True,
            "limit_a": limit if limit is not None and 1 <= limit <= 1000 else None,
            "busiest": busiest,
            "phases": rows,
            "cars": [v[0] for v in cars.values()],
            "sample_time": datetime.fromtimestamp(now, UTC).isoformat(),
        }
        if control:
            self.attrs.update(observation_only=False, limit_control=control.attrs)
