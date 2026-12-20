# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Power settings of the inverter and the charger."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .house import SimEntity
from .model import CHARGE, EXPORT


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add them all."""
    sim = entry.runtime_data
    add(
        [
            SimPower(sim, "inverter", "grid_charge_power", "Grid charge power"),
            SimPower(sim, "inverter", "grid_discharge_power", "Grid discharge power"),
            SimAmps(sim, "charger", "car_current", "Charge current"),
        ]
    )


class SimPower(SimEntity, NumberEntity):
    """Only there while its mode is selected, as on the real thing."""

    platform_domain = "number"
    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = "W"
    _attr_native_min_value = 0
    _attr_native_max_value = 5000
    _attr_native_step = 10

    @property
    def _field(self) -> str:
        charging = self.entity_id.endswith("grid_charge_power")
        return "charge_kw" if charging else "discharge_kw"

    @property
    def available(self) -> bool:
        """Whether the matching mode is on."""
        mode = CHARGE if self._field == "charge_kw" else EXPORT
        return self.sim.model.switches.mode == mode

    @property
    def native_value(self) -> float:
        """The setting in watts."""
        return getattr(self.sim.model.switches, self._field) * 1000

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        setattr(self.sim.model.switches, self._field, value / 1000)
        self.sim.tick(dt_util.now())


class SimAmps(SimEntity, NumberEntity):
    """The charging current."""

    platform_domain = "number"
    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = "A"
    _attr_native_min_value = 6
    _attr_native_max_value = 32

    @property
    def native_value(self) -> float:
        """The setting."""
        return self.sim.model.switches.car_amps

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        self.sim.model.switches.car_amps = int(value)
        self.sim.tick(dt_util.now())
