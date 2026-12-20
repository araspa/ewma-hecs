# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A pretend house for trying HECS without risking a real one."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .history import async_seed
from .house import DOMAIN, SimHouse

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.WEATHER,
]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register the actions that bend reality."""

    def house() -> SimHouse:
        return hass.config_entries.async_loaded_entries(DOMAIN)[0].runtime_data

    async def change(call: ServiceCall) -> None:
        sim = house()
        for key, value in call.data.items():
            target = sim.model.switches if hasattr(sim.model.switches, key) else None
            setattr(target or sim.model, key, value)
        sim.tick(dt_util.now())

    async def seed(call: ServiceCall) -> None:
        await async_seed(hass, house().model, int(call.data.get("days", 60)))

    hass.services.async_register(DOMAIN, "set", change)
    hass.services.async_register(DOMAIN, "seed_history", seed)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Build the house and let time pass."""
    sim = SimHouse(hass)
    await sim.async_load()
    entry.runtime_data = sim
    sim.tick(dt_util.now())
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(sim.start(timedelta(seconds=5)))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Demolish the house."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
