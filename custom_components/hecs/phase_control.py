# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""Feed the phase readings and the cars to the phase limit, and say what it does.

Off unless the owner turns it on. Not yet tested in a real three-phase home.
It sends nothing: the car controller takes the bound as one more upper limit.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from .const import CONF_PHASE_LIMIT, CONF_PHASE_MARGIN, PHASE_MARGIN_A
from .core import ev
from .core.phase_limit import Charger, PhaseLimit, Reading
from .phases import _number, _read

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator
    from .devices import Car

HELD = "Held back: one phase is near its limit"
PAUSED = "Paused: one phase has no room for this car"
INFO = "phase_limit"  # HECS is doing its job
FAULT = "phase_readings"  # HECS cannot do its job


class PhaseControl:
    """The phase limit for one home, when it is turned on."""

    def __init__(self, hub: HecsCoordinator) -> None:
        self.hub = hub
        limit = _number(hub.options.get(CONF_PHASE_LIMIT))
        margin = _number(hub.options.get(CONF_PHASE_MARGIN))
        margin = PHASE_MARGIN_A if margin is None else max(margin, 0.0)
        self.ready = limit is not None and limit > margin
        self.limit = PhaseLimit(limit if self.ready and limit else 0.0, margin)
        self.live: bool | None = None  # whether the last tick could send orders
        self.attrs: dict[str, Any] = {}

    def _readings(self, now: float) -> dict[int, Reading | None]:
        sensors = [self.hub.options.get(f"phase_current_{p}") for p in (1, 2, 3)]
        found: dict[int, Reading | None] = {}
        for phase, entity in enumerate(sensors, 1):
            status, amps, _ = _read(self.hub, entity, "current", now)
            state = (
                self.hub.hass.states.get(entity) if status == "ok" and entity else None
            )
            found[phase] = (
                Reading(amps, state.last_reported.timestamp())
                if state is not None and amps is not None and sensors.count(entity) == 1
                else None
            )
        return found

    @staticmethod
    def _lines(car: Car) -> tuple[int, ...]:
        """The phases a car uses. A single phase that is not known counts as all."""
        line = car.data.get("supply_phase")
        if car.control.spec.phases == 1 and type(line) is int and 1 <= line <= 3:
            return (line,)
        return (1, 2, 3)

    def _charger(self, car: Car, live: bool) -> Charger | None:
        state, control, spec = car.state, car.control, car.control.spec
        if state.home is False or state.plugged is False:
            self.limit.forget(car.key)
            return None
        if not state.location_ok or state.plugged is not True:
            return None  # unknown for a moment, so nothing is forgotten
        power = car.home_charge_power()
        draw = None if power is None else power / spec.kw(1)
        if live:
            if car.mode == ev.OFF or not car.controllable:
                return None
            # A charge that somebody else started is never touched.
            ours = control.ours or control.left_behind or car.mode == ev.NOW
            if state.charging and not ours:
                return None
        elif not state.charging or draw is None:
            return None
        if live and control.ours and control.amps:
            now = control.amps
        else:
            now = round(draw) if state.charging and draw is not None else 0
        least = spec.min_amps if spec.adjustable else spec.max_amps
        return Charger(car.key, self._lines(car), least, spec.max_amps, now, draw)

    def tick(self, now: float, order: Sequence[str], problems: dict[str, str]) -> None:
        """Read the phases, and say in Health what that means for the cars."""
        problems.pop(INFO, None)
        problems.pop(FAULT, None)
        if not self.ready:
            self.attrs = {}
            problems[FAULT] = (
                "Phase limit is on but cannot work: enter a current limit that is "
                "higher than the margin"
            )
            return
        live = bool(self.hub.control)
        if live is not self.live:
            # What was only watched must not hold back a real charge.
            self.limit.held.clear()
            self.live = live
        cars = [
            found
            for key in order
            if (car := self.hub.cars.get(key)) is not None
            and (found := self._charger(car, live)) is not None
        ]
        readings = self._readings(now)
        self.limit.update(now, readings, cars)
        self._say(readings, cars, live, problems)

    def _say(
        self,
        readings: dict[int, Reading | None],
        cars: Sequence[Charger],
        live: bool,
        problems: dict[str, str],
    ) -> None:
        notes: list[str] = []
        lost: list[str] = []
        rows = []
        for charger in cars:
            car = self.hub.cars[charger.key]
            name, held = car.name, self.limit.held_amps(charger.key)
            missing = [p for p in charger.phases if readings[p] is None]
            rows.append({"name": name, "held_a": held, "no_reading": missing})
            if missing:
                lines = ", ".join(f"L{p}" for p in missing)
                what = (
                    f"{name} is given no more than its lowest current"
                    if charger.min_amps < charger.max_amps
                    else f"{name} is not started"
                )
                lost.append(f"no fresh current in amps for {lines}, so {what}")
            elif held == 0 and live and car.state.charging and not self.hub.data.ok:
                notes.append(
                    f"a phase is over its limit and HECS cannot pause {name} while "
                    "the power meters are lost, so it is kept at its lowest current"
                )
            elif held == 0:
                notes.append(f"{name} is paused")
            elif held is not None:
                notes.append(f"{name} is held at {held} A or less")
            if charger.phases == (1, 2, 3) and car.control.spec.phases == 1:
                notes.append(
                    f"choose the supply phase of {name}; until then all three count"
                )
        self.attrs = {
            "target_a": self.limit.target,
            "watching": not live,
            "cars": rows,
        }
        head = "Phase limit"
        if not live:
            why = "Watching only" if self.hub.watch_only else "Control is off"
            head = f"{why}, so this is only what the phase limit would do"
        if notes:
            problems[INFO] = f"{head}: {'; '.join(notes)}"
        if lost:
            problems[FAULT] = f"{head}: {'; '.join(lost)}"

    def bound(self, key: str) -> int | None:
        """One more upper bound on this car's amps, or None."""
        return self.limit.bound(key) if self.ready else None

    def took(self, key: str, command: ev.CarCommand) -> None:
        """Note what a car was told."""
        car = self.limit.cars.get(key)
        if car is not None and command.on is not False:
            self.limit.took(key, command.amps if command.on else car.now)
