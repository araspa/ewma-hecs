# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the meters say."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .house import SimEntity, SimHouse
from .model import House

type Read = Callable[[House], float]

# key, name, device, kind, reading. Power is in W, as most inverters report it.
SENSORS: list[tuple[str, str, str, str, Read]] = [
    ("grid_power", "Grid power", "inverter", "power", lambda h: h.grid),
    ("solar_power", "Solar power", "inverter", "power", lambda h: h.pv),
    ("solar_north", "Solar string 1", "inverter", "power", lambda h: h.north),
    ("solar_west", "Solar string 2", "inverter", "power", lambda h: h.west),
    ("battery_power", "Battery power", "inverter", "power", lambda h: h.battery),
    ("battery_level", "Battery level", "inverter", "battery", lambda h: h.soc),
    ("house_power", "House power", "inverter", "power", lambda h: h.load),
    ("car_power", "Charger power", "charger", "power", lambda h: h.car),
    ("car_level", "Car battery level", "charger", "battery", lambda h: h.car_soc),
    ("pool_power", "Pool pump power", "house", "power", lambda h: h.pool),
    ("hot_water_power", "Hot water power", "house", "power", lambda h: h.water),
    ("ac_power", "Air conditioner power", "house", "power", lambda h: h.ac),
    ("dishwasher_power", "Dishwasher power", "house", "power", lambda h: h.dishes),
    ("outdoor", "Outdoor temperature", "house", "temp", lambda h: h.outdoor),
    ("indoor", "Living room temperature", "house", "temp", lambda h: h.indoor),
]
KINDS = {
    "power": (SensorDeviceClass.POWER, "W"),
    "battery": (SensorDeviceClass.BATTERY, "%"),
    "temp": (SensorDeviceClass.TEMPERATURE, "°C"),
}


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add them all."""
    add(SimSensor(entry.runtime_data, *row) for row in SENSORS)


class SimSensor(SimEntity, SensorEntity):
    """One meter."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, sim: SimHouse, key: str, name: str, device: str, kind: str, read: Read
    ) -> None:
        """Pick the unit."""
        super().__init__(sim, device, key, name)
        self.read, self.scale = read, 1000 if kind == "power" else 1
        self._attr_device_class, self._attr_native_unit_of_measurement = KINDS[kind]
        self._attr_suggested_display_precision = 0 if kind == "power" else 1

    @property
    def available(self) -> bool:
        """The power meters can be made to go quiet."""
        return self.scale == 1 or self.sim.model.switches.meters

    @property
    def native_value(self) -> float:
        """The reading."""
        return round(self.read(self.sim.model) * self.scale, 2)
