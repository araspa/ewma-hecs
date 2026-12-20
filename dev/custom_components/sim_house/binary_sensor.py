# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whether the car is plugged in."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .house import SimEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the plug."""
    add([SimPlug(entry.runtime_data, "charger", "car_plugged", "Car plugged in")])


class SimPlug(SimEntity, BinarySensorEntity):
    """The charging cable."""

    platform_domain = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.PLUG

    @property
    def is_on(self) -> bool:
        """Plugged in or not."""
        return self.sim.model.switches.plugged
