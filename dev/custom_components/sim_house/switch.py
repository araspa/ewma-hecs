# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Things that turn on and off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .house import SimEntity, SimHouse


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add them all."""
    sim = entry.runtime_data
    add(
        [
            SimSwitch(sim, "charger", "car_charge", "Charge", "car_on"),
            SimSwitch(sim, "house", "pool_pump", "Pool pump", "pool"),
            SimSwitch(sim, "house", "hot_water", "Hot water", "hot_water"),
        ]
    )


class SimSwitch(SimEntity, SwitchEntity):
    """One switch on the model."""

    platform_domain = "switch"

    def __init__(
        self, sim: SimHouse, device: str, key: str, name: str, field: str
    ) -> None:
        """Remember which part it switches."""
        super().__init__(sim, device, key, name)
        self.field = field

    @property
    def is_on(self) -> bool:
        """The state of the model."""
        return getattr(self.sim.model.switches, self.field)

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Turn on."""
        self._set(True)

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Turn off."""
        self._set(False)

    def _set(self, value: bool) -> None:
        setattr(self.sim.model.switches, self.field, value)
        self.sim.tick(dt_util.now())
