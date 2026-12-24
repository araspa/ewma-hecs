# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Power and energy sensors for inverters HECS reads itself.

Home Assistant's Energy dashboard needs lifetime totals in kWh. Owners who connect an
inverter straight to HECS have no other integration to provide them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .coordinator import HecsCoordinator
from .entity import HecsEntity
from .meters import Meters

LONGEST_GAP_S = 300  # do not guess what happened in a longer gap


def _net(first: float | None, second: float | None) -> float | None:
    return None if first is None or second is None else first - second


@dataclass(frozen=True, kw_only=True)
class MeterSensor(SensorEntityDescription):
    """A meter reading and how to take it."""

    value: Callable[[Meters], float | None]
    needs: str = ""  # an attribute of the coordinator that has to be true


def _power(
    key: str, value: Callable[[Meters], float | None], needs: str = ""
) -> MeterSensor:
    return MeterSensor(
        key=key,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=value,
        needs=needs,
    )


def _energy(
    key: str, value: Callable[[Meters], float | None], needs: str = ""
) -> MeterSensor:
    return MeterSensor(
        key=key,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        value=value,
        needs=needs,
    )


POWERS = (
    _power("solar_power", lambda m: m.pv, "has_solar"),
    _power("grid_power", lambda m: _net(m.grid_in, m.grid_out)),
    _power("battery_power", lambda m: _net(m.batt_in, m.batt_out), "has_battery"),
    MeterSensor(
        key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda m: m.soc,
        needs="has_battery",
    ),
)
TOTALS = (
    _energy("solar_energy", lambda m: m.pv, "has_solar"),
    _energy("grid_energy_in", lambda m: m.grid_in),
    # Not only solar sells: a battery can too.
    _energy("grid_energy_out", lambda m: m.grid_out),
    _energy("battery_energy_in", lambda m: m.batt_in, "has_battery"),
    _energy("battery_energy_out", lambda m: m.batt_out, "has_battery"),
)


class MeterPower(HecsEntity, RestoreSensor):
    """What a meter says right now."""

    entity_description: MeterSensor

    @property
    @override
    def native_value(self) -> float | None:
        """The reading."""
        return self.entity_description.value(self.hub.data.meters)


class MeterTotal(HecsEntity, RestoreSensor):
    """Energy since HECS was installed, added up from the power readings."""

    entity_description: MeterSensor
    _last: tuple[float, float] | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Carry on from the last total."""
        await super().async_added_to_hass()
        self._attr_native_value = 0.0
        if (saved := await self.async_get_last_sensor_data()) is not None:
            try:
                self._attr_native_value = float(str(saved.native_value))
            except ValueError:
                self._attr_native_value = 0.0
        self._add()

    @callback
    def _add(self) -> None:
        now = dt_util.utcnow().timestamp()
        kw = self.entity_description.value(self.hub.data.meters)
        if kw is None:
            self._last = None
            return
        if self._last is not None:
            then, before = self._last
            if 0 < now - then <= LONGEST_GAP_S:
                total = float(str(self._attr_native_value or 0))
                added = (before + kw) / 2 * (now - then) / 3600
                self._attr_native_value = round(total + added, 5)
        self._last = (now, kw)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        self._add()
        super()._handle_coordinator_update()


def meter_sensors(hub: HecsCoordinator) -> list[MeterPower | MeterTotal]:
    """Sensors for a house with a direct connection. Others already have them."""
    if not hub.links:
        return []
    return [
        *(MeterPower(hub, d) for d in POWERS if not d.needs or getattr(hub, d.needs)),
        *(MeterTotal(hub, d) for d in TOTALS if not d.needs or getattr(hub, d.needs)),
    ]
