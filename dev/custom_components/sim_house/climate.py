# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""One air conditioner."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .house import SimEntity


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add it."""
    add([SimAircon(entry.runtime_data, "house", "air_conditioner", "Air conditioner")])


class SimAircon(SimEntity, ClimateEntity):
    """Cools or heats the one room there is."""

    platform_domain = "climate"
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT]
    _attr_temperature_unit = "°C"
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    @property
    def hvac_mode(self) -> HVACMode:
        """Off, cool or heat."""
        return HVACMode(self.sim.model.switches.ac)

    @property
    def current_temperature(self) -> float:
        """The room."""
        return round(self.sim.model.indoor, 1)

    @property
    def target_temperature(self) -> float:
        """The thermostat."""
        return self.sim.model.switches.ac_target

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Change the mode."""
        self.sim.model.switches.ac = hvac_mode.value
        self.sim.tick(dt_util.now())

    async def async_turn_on(self) -> None:
        """Cool."""
        await self.async_set_hvac_mode(HVACMode.COOL)

    async def async_turn_off(self) -> None:
        """Stop."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Move the thermostat."""
        self.sim.model.switches.ac_target = float(kwargs["temperature"])
        self.sim.tick(dt_util.now())
