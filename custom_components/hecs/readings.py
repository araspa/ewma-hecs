# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reading entity states safely. Unknown is always None, never zero."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from math import isfinite

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_HOME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
)

from .core.counter import Count

NOT_PLUGGED = {
    "available",
    "away",
    "disconnected",
    "ev_disconnected",
    "ev_not_connected",
    "no_vehicle",
    "not_connected",
    "not_plugged_in",
    "notconnected",
    "unplugged",
    "vehicle_not_connected",
    "a",  # IEC 61851 state A
    "a1",
    "a2",
    "nocar",
    "no_car",
}
CHARGING = {"charging", "c", "c1", "c2", "evcharging", "ev_charging", "charge"}
# The cable is in, and the car does not charge.
WAITING = {
    "connected",
    "plugged",
    "plugged_in",
    "ev_connected",
    "vehicle_connected",
    "preparing",
    "awaiting_start",
    "ready_to_charge",
    "paused",
    "stopped",
    "finishing",
    "complete",
    "completed",
    "charging_complete",
    "suspended_ev",
    "suspended_evse",
    "suspendedev",
    "suspendedevse",
    "b",
    "b1",
    "b2",
}
NOT_CHARGING = NOT_PLUGGED | WAITING | {"not_charging", "idle"}
GONE = {STATE_UNAVAILABLE, STATE_UNKNOWN, "", "none"}


def text(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """The state as text, or None when there is no usable state."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state.lower() in GONE:
        return None
    return state.state


def number(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """The state as a number, or None."""
    raw = text(hass, entity_id)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if isfinite(value) else None


def _unit(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    return state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None


def power(hass: HomeAssistant, entity_ids: Iterable[str] | None) -> float | None:
    """The sum in kW. One missing meter makes the whole sum unknown."""
    total = 0.0
    seen = False
    for entity_id in dict.fromkeys(entity_ids or ()):  # saved twice counts once
        value = number(hass, entity_id)
        if value is None:
            return None
        unit = _unit(hass, entity_id)
        if unit in PowerConverter.VALID_UNITS:
            value = PowerConverter.convert(value, unit, UnitOfPower.KILO_WATT)
        elif unit:
            return None  # amps or kWh, say, do not tell the power
        else:
            value /= 1000
        total += value
        seen = True
    return total if seen else None


def energy(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """An energy reading in kWh."""
    value = number(hass, entity_id)
    if value is None or entity_id is None:
        return None
    unit = _unit(hass, entity_id)
    if unit in EnergyConverter.VALID_UNITS:
        return EnergyConverter.convert(value, unit, UnitOfEnergy.KILO_WATT_HOUR)
    return value


def count(hass: HomeAssistant, entity_ids: Iterable[str] | None) -> Count | None:
    """What the energy counters show together. One that is away hides the sum."""
    kwh = step = 0.0
    reported = 0.0
    for entity_id in dict.fromkeys(entity_ids or ()):
        value, raw = energy(hass, entity_id), text(hass, entity_id)
        state = hass.states.get(entity_id)
        if value is None or raw is None or state is None:
            return None
        unit = _unit(hass, entity_id)
        if unit not in EnergyConverter.VALID_UNITS:
            return None
        places = Decimal(raw).as_tuple().exponent
        smallest = 10.0 ** min(places, 0) if isinstance(places, int) else 0.0
        kwh += value
        step += EnergyConverter.convert(smallest, unit, UnitOfEnergy.KILO_WATT_HOUR)
        reported = max(reported, state.last_reported.timestamp())
    return Count(kwh, reported, step) if reported else None


def temperature(
    hass: HomeAssistant, entity_id: str | None, max_age: float | None = None
) -> float | None:
    """A temperature in Celsius, from a sensor, climate or weather entity.

    With max_age, a reading that old is treated as missing: a weather feed that
    froze hours ago still shows a normal-looking number.
    """
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return None
    if max_age is not None:
        seconds = age(hass, [entity_id])
        if (
            state.attributes.get("restored")
            or seconds is None
            or not 0 <= seconds <= max_age
        ):
            return None
    domain = entity_id.partition(".")[0]
    if domain in ("climate", "weather"):
        key = "current_temperature" if domain == "climate" else "temperature"
        raw = state.attributes.get(key)
        unit = state.attributes.get(
            "temperature_unit", hass.config.units.temperature_unit
        )
        value = float(raw) if isinstance(raw, int | float) else None
    else:
        value = number(hass, entity_id)
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if value is None:
        return None
    if unit == UnitOfTemperature.FAHRENHEIT:
        value = TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)
    return value if -60 <= value <= 70 else None


def working_thermometers(
    hass: HomeAssistant, entity_ids: Iterable[str] | None
) -> frozenset[str]:
    """The sensors that `average_temperature` takes its mean from."""
    return frozenset(
        e for e in entity_ids or () if temperature(hass, e, 3600) is not None
    )


def average_temperature(
    hass: HomeAssistant, entity_ids: Iterable[str] | None
) -> float | None:
    """Mean of the sensors that are working."""
    values = [temperature(hass, e, 3600) for e in entity_ids or ()]
    good = [v for v in values if v is not None]
    return sum(good) / len(good) if good else None


def on(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    """True, False, or None when unknown."""
    raw = text(hass, entity_id)
    if raw is None or entity_id is None:
        return None
    if entity_id.startswith(("person.", "device_tracker.")):
        # A person in another zone, such as work, is not at home.
        return raw.lower() == STATE_HOME
    return raw.lower() not in (STATE_OFF, "false", "0", "not_home", "idle", "closed")


def _word(raw: str) -> str:
    """A status text in one spelling: EV Charging and ev-charging are ev_charging."""
    return raw.strip().lower().replace("-", "_").replace(" ", "_")


def plugged(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    """Whether the car is plugged in, from a binary sensor or a status text."""
    raw = text(hass, entity_id)
    if raw is None:
        return None
    if raw.lower() in (STATE_ON, STATE_OFF):
        return raw.lower() == STATE_ON
    return _word(raw) not in NOT_PLUGGED


def is_charging(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    """Whether a charger status text says it is charging right now.

    A word in neither list is unknown: Charging (solar) is not a stopped car.
    """
    raw = text(hass, entity_id)
    if raw is None:
        return None
    word = _word(raw)
    if word in CHARGING:
        return True
    return False if word in NOT_CHARGING else None


def age(
    hass: HomeAssistant, entity_ids: Iterable[str] | None, *, oldest: bool = False
) -> float | None:
    """Seconds since the newest report, or the oldest for a sum of meters."""
    now = dt_util.utcnow()
    ages = [
        (now - state.last_reported).total_seconds()
        for e in entity_ids or ()
        if (state := hass.states.get(e)) is not None
    ]
    if not ages:
        return None
    return max(ages) if oldest else min(ages)
