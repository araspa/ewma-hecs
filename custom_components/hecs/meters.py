# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reads the meters and settles which way is positive."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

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
    CONF_HAS_BATTERY,
    CONF_HAS_SOLAR,
    CONF_LOAD_POWER,
    CONF_NO_EXPORT,
    CONF_SOLAR_POWER,
    LAYOUT_SPLIT,
    STALE_AFTER_S,
)
from .link import Reading


@dataclass(frozen=True)
class Meters:
    """One reading of the house in kW. None means the meter did not answer."""

    pv: float | None = None
    grid_in: float | None = None
    grid_out: float | None = None
    batt_in: float | None = 0.0
    batt_out: float | None = 0.0
    soc: float | None = None
    load: float | None = None
    missing: tuple[str, ...] = ()
    independent_load: bool = False

    @property
    def ok(self) -> bool:
        """Whether everything needed for control answered."""
        return not self.missing


def makes_power(options: Mapping[str, Any]) -> bool:
    """Whether the home has solar or a battery, so that it can send power out."""
    return bool(options.get(CONF_HAS_SOLAR) or options.get(CONF_HAS_BATTERY))


def no_export(options: Mapping[str, Any]) -> bool:
    """Whether the owner said that no power goes out, and no sensor measures it."""
    return bool(
        options.get(CONF_NO_EXPORT)
        and options.get(CONF_GRID_LAYOUT) == LAYOUT_SPLIT
        # Without this sensor an inverter link measures the grid, both ways.
        and options.get(CONF_GRID_IMPORT)
        and not options.get(CONF_GRID_EXPORT)
    )


def read_meters(
    hass: HomeAssistant, options: Mapping[str, Any], link: Reading | None = None
) -> Meters:
    """Read the meters. Positive is never ambiguous after this.

    `link` is what a direct connection says. A sensor the owner picked wins.
    """
    o = options
    missing: list[str] = []

    def split(
        layout: str, net: str, flip: str, first: str, second: str, name: str
    ) -> tuple[float | None, float | None]:
        direct = getattr(link, name, None)
        if direct is not None and not o.get(net) and not o.get(first):
            if o.get(layout) != LAYOUT_SPLIT or not o.get(second):
                return max(direct, 0.0), max(-direct, 0.0)
            # The sensor the owner picked says its own direction, the link the other.
            own = readings.power(hass, o.get(second))
            if own is None:
                missing.append(name)
                return None, None
            return max(direct, 0.0), abs(own)
        if o.get(layout) == LAYOUT_SPLIT:
            a = readings.power(hass, o.get(first))
            b = readings.power(hass, o.get(second))
            if a is not None and not o.get(second):
                if not makes_power(o) or (name == "grid" and no_export(o)):
                    return abs(a), 0.0
                # As zero, every kW that goes out would count as used in the house.
                missing.append(second.replace("_", " "))
                return abs(a), None
            if a is None or b is None:
                missing.append(name)
                return None, None
            return abs(a), abs(b)
        value = readings.power(hass, o.get(net))
        if value is None:
            missing.append(name)
            return None, None
        if o.get(flip):
            value = -value
        return max(value, 0.0), max(-value, 0.0)

    grid_in, grid_out = split(
        CONF_GRID_LAYOUT,
        CONF_GRID_POWER,
        CONF_GRID_FLIP,
        CONF_GRID_IMPORT,
        CONF_GRID_EXPORT,
        "grid",
    )
    pv: float | None = 0.0
    if o.get(CONF_HAS_SOLAR):
        pv = readings.power(hass, o.get(CONF_SOLAR_POWER))
        if link and not o.get(CONF_SOLAR_POWER):
            pv = link.pv
        if pv is None and _is_night(hass):
            pv = 0.0  # many inverters go to sleep after sunset
        if pv is None:
            missing.append("solar")
        else:
            pv = max(pv, 0.0)
    batt_in: float | None = 0.0
    batt_out: float | None = 0.0
    soc = None
    if o.get(CONF_HAS_BATTERY):
        batt_in, batt_out = split(
            CONF_BATTERY_LAYOUT,
            CONF_BATTERY_POWER,
            CONF_BATTERY_FLIP,
            CONF_BATTERY_CHARGE,
            CONF_BATTERY_DISCHARGE,
            "battery",
        )
        soc = readings.number(hass, o.get(CONF_BATTERY_SOC))
        if link and not o.get(CONF_BATTERY_SOC):
            soc = link.soc
        if soc is None or not 0 <= soc <= 100:
            soc = None
            missing.append("battery charge level")
    load = readings.power(hass, o.get(CONF_LOAD_POWER))
    quiet = readings.age(hass, o.get(CONF_LOAD_POWER), oldest=True)
    if quiet is not None and quiet > STALE_AFTER_S:
        load = None  # a sensor that fell silent: the other meters say more
    if link and not o.get(CONF_LOAD_POWER):
        load = link.load
    independent_load = load is not None and bool(o.get(CONF_LOAD_POWER))
    if (
        load is None
        and pv is not None
        and grid_in is not None
        and grid_out is not None
        and batt_in is not None
        and batt_out is not None
    ):
        load = pv + grid_in + batt_out - grid_out - batt_in
    if load is not None:
        load = max(load, 0.0)
    watched = [
        e
        for key in (
            CONF_GRID_POWER,
            CONF_GRID_IMPORT,
            CONF_GRID_EXPORT,
            CONF_SOLAR_POWER,
            CONF_BATTERY_POWER,
            CONF_BATTERY_DISCHARGE,
            CONF_BATTERY_CHARGE,
        )
        for e in o.get(key) or ()
    ]
    age = readings.age(hass, watched)
    if not missing and age is not None and age > STALE_AFTER_S:
        missing.append("fresh readings")
    return Meters(
        pv,
        grid_in,
        grid_out,
        batt_in,
        batt_out,
        soc,
        load,
        tuple(missing),
        independent_load,
    )


def _is_night(hass: HomeAssistant) -> bool:
    sun = hass.states.get("sun.sun")
    if sun is not None:
        return sun.state == "below_horizon"
    return not 5 <= dt_util.now().hour < 20
