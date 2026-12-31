# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Gives core/stuck.py the sensors, and says in words what it found.

A warning only. Nothing here changes a reading, the plan or an order.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.core import State
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

from . import readings
from .const import (
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_LAYOUT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_EXPORT,
    CONF_GRID_FLIP,
    CONF_GRID_IMPORT,
    CONF_GRID_LAYOUT,
    CONF_GRID_POWER,
    CONF_LOAD_POWER,
    CONF_OUTDOOR,
    CONF_SOLAR_POWER,
    LAYOUT_SPLIT,
    STALE_AFTER_S,
)
from .core.stuck import Found, Sample, Watch
from .link import Reading
from .meters import _is_night, makes_power, no_export

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

POWER, SOC, OUTDOOR = "stuck_power", "stuck_soc", "stuck_outdoor"
# Told to the owner, and kept out of everything that decides what HECS does.
KEYS = (POWER, SOC, OUTDOOR)

# A level or a temperature is reported less often than a power.
SLOW_REPORT_S = 3600.0
_HOUSE, _GRID, _SOLAR, _BATTERY = "house", "grid", "solar", "battery"
_CHECK = "Restart that device or its integration, or choose another sensor."


class StuckWatch:
    """Watches one house for sensors that stand still."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Start knowing nothing."""
        self.hub = hub
        self.watch = Watch()

    def problems(self, now: float, link: Reading | None) -> dict[str, str]:
        """What looks stuck now, as sentences for the Health sensor."""
        hub = self.hub
        samples, complete = self._power(now, link)
        answer: dict[str, str] = {}
        if found := self.watch.power(now, samples, complete):
            answer[POWER] = self._power_words(found, link)

        soc_id = hub.options.get(CONF_BATTERY_SOC) if hub.has_battery else None
        flows = [s for s in samples if s.id.startswith(f"{_BATTERY}:")]
        battery = None
        if flows and all(s.value is not None for s in flows):
            # What takes power from the house goes into the battery.
            battery = -sum(s.sign * (s.value or 0.0) for s in flows)
        state = self._reporting(soc_id, now, SLOW_REPORT_S)
        level = readings.number(hub.hass, soc_id) if state else None
        if level is not None and not 0 <= level <= 100:
            level = None
        step = _step(state) if state else 0.0
        if found := self.watch.soc(
            now, Sample(soc_id or "", level, step), battery, hub.rated
        ):
            went = "went into" if found.moved > 0 else "came out of"
            answer[SOC] = (
                f"The battery level sensor ({self._name(found.values[0][0])}) has "
                f"shown exactly {found.values[0][1]:g}% since {_when(found.since)}, "
                f"while about {abs(found.moved):.1f} kWh {went} the battery. {_CHECK}"
            )

        outdoor = hub.options.get(CONF_OUTDOOR)
        temperature = None
        if self._reporting(outdoor, now, SLOW_REPORT_S):
            temperature = readings.temperature(hub.hass, outdoor)
        forecast = hub.forecasts.outlook(now)
        if found := self.watch.temperature(
            now,
            Sample(outdoor or "", temperature),
            forecast[0] if forecast else None,
        ):
            answer[OUTDOOR] = (
                f"The outside temperature sensor ({self._name(found.values[0][0])}) "
                f"has shown exactly {found.values[0][1]:.1f} °C since "
                f"{_when(found.since)}, while the weather forecast changed by "
                f"{found.moved:.0f} degrees. {_CHECK}"
            )
        return answer

    # ------------------------------------------------------------- the meters

    def _power(self, now: float, link: Reading | None) -> tuple[list[Sample], bool]:
        """Every flow of the house, and whether none is left out.

        The directions are those of meters.read_meters.
        """
        o = self.hub.options
        samples: list[Sample] = []
        complete = True

        def add(
            role: str,
            entity_ids: Iterable[str] | None,
            sign: int,
            size: bool = False,
            night: bool = False,
        ) -> bool:
            ids = list(dict.fromkeys(entity_ids or ()))
            for entity_id in ids:
                state = self._reporting(entity_id, now, STALE_AFTER_S)
                value = readings.power(self.hub.hass, [entity_id]) if state else None
                if value is not None and size:
                    value = abs(value)
                step = _power_step(state) if state and value is not None else 0.0
                if night and value is None and _is_night(self.hub.hass):
                    value = 0.0  # many inverters sleep after sunset
                samples.append(Sample(f"{role}:{entity_id}", value, step, sign))
            return bool(ids)

        def linked(role: str, value: float | None, sign: int) -> None:
            samples.append(Sample(f"{role}:", value, 0.0, sign))

        def split(
            role: str,
            keys: tuple[str, str, str, str, str],
            sign: int,  # of a positive net value: into the grid or battery
        ) -> bool:
            layout, net, flip, first, second = keys
            direct = getattr(link, role, None)
            two = o.get(layout) == LAYOUT_SPLIT
            if direct is not None and not o.get(net) and not o.get(first):
                if two and o.get(second):
                    linked(role, max(direct, 0.0), sign)
                    return add(role, o.get(second), -sign, size=True)
                linked(role, direct, sign)
                return True
            if two:
                found = add(role, o.get(first), sign, size=True)
                if add(role, o.get(second), -sign, size=True):
                    return found
                # No second sensor is fine only when nothing can go that way.
                return found and (
                    not makes_power(o) or (role == _GRID and no_export(o))
                )
            return add(role, o.get(net), -sign if o.get(flip) else sign)

        grid = (
            CONF_GRID_LAYOUT,
            CONF_GRID_POWER,
            CONF_GRID_FLIP,
            CONF_GRID_IMPORT,
            CONF_GRID_EXPORT,
        )
        complete &= split(_GRID, grid, 1)
        solar = self.hub.has_solar
        if solar and not add(_SOLAR, o.get(CONF_SOLAR_POWER), 1, night=True):
            if link and link.pv is not None:
                linked(_SOLAR, link.pv, 1)
            else:
                complete = False
        if self.hub.has_battery:
            battery = (
                CONF_BATTERY_LAYOUT,
                CONF_BATTERY_POWER,
                CONF_BATTERY_FLIP,
                CONF_BATTERY_CHARGE,
                CONF_BATTERY_DISCHARGE,
            )
            complete &= split(_BATTERY, battery, -1)
        # A house figure worked out from the others always adds up, so it is no
        # evidence. Only the owner's own house sensor closes the sum.
        complete &= add(_HOUSE, o.get(CONF_LOAD_POWER), -1)
        return samples, complete

    def _reporting(
        self, entity_id: str | None, now: float, within: float
    ) -> State | None:
        """The state of a sensor that still reports. A silent one is told as stale."""
        state = self.hub.hass.states.get(entity_id) if entity_id else None
        if state is None or now - state.last_reported.timestamp() > within:
            return None
        return state

    # ------------------------------------------------------------------ words

    def _name(self, entity_id: str) -> str:
        state = self.hub.hass.states.get(entity_id)
        return state.name if state else entity_id

    def _power_words(self, found: Found, link: Reading | None) -> str:
        named: list[tuple[str, str]] = []
        for key, value in found.values:
            role, _, entity_id = key.partition(":")
            state = self.hub.hass.states.get(entity_id) if entity_id else None
            if state is None:
                named.append((f"{role} power read from the inverter", _kw(value)))
                continue
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) or "W"
            named.append(
                (f"{role} power sensor ({state.name})", f"{state.state} {unit}")
            )
        since = _when(found.since)
        if len(named) == 1:
            name, shown = named[0]
            return (
                f"The {name} has shown exactly {shown} since {since} while the other "
                f"meters moved. {_CHECK}"
            )
        listed = " and ".join(f"the {name} at {shown}" for name, shown in named)
        return (
            f"These have not changed since {since} while the other meters moved: "
            f"{listed}. At least one of them looks stuck. Restart those devices or "
            "their integrations, or choose other sensors."
        )

    # ----------------------------------------------------------------- saving

    def dump(self) -> dict[str, Any]:
        """What must survive a restart."""
        return self.watch.dump()

    def load(self, data: Any) -> None:
        """Take it back."""
        self.watch.load(data)


def _step(state: State) -> float:
    """The smallest change the text of a number can show."""
    try:
        places = Decimal(state.state).as_tuple().exponent
    except ArithmeticError:
        return 0.0
    return 10.0 ** min(places, 0) if isinstance(places, int) else 0.0


def _power_step(state: State) -> float:
    """The same for a power sensor, in kW."""
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in PowerConverter.VALID_UNITS:
        return PowerConverter.convert(_step(state), unit, UnitOfPower.KILO_WATT)
    return _step(state) / 1000


def _kw(value: float) -> str:
    return f"{abs(value):.2f} kW"


def _when(ts: float) -> str:
    """A fixed time of day, so the sentence does not change every tick."""
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime("%d %b %H:%M")
