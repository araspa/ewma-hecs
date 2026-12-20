# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The inverter's battery mode, with the names the Fronius Modbus integration uses."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .house import SimEntity
from .model import MODES


async def async_setup_entry(
    _hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback
) -> None:
    """Add the mode."""
    sim = entry.runtime_data
    add([SimMode(sim, "inverter", "storage_control_mode", "Storage control mode")])


class SimMode(SimEntity, SelectEntity):
    """Like many real inverters, it stays in its last mode until told otherwise."""

    platform_domain = "select"
    _attr_options = MODES

    @property
    def current_option(self) -> str:
        """The mode now."""
        return self.sim.model.switches.mode

    async def async_select_option(self, option: str) -> None:
        """Change the mode."""
        self.sim.model.switches.mode = option
        self.sim.tick(dt_util.now())
