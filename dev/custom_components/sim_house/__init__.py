# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A pretend house for trying HECS without risking a real one."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CALL_SERVICE, Platform
from homeassistant.core import (
    Event,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .history import async_seed
from .house import DOMAIN, EXPORT_LIMIT, SimHouse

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


def written(domain: str, service: str, data: Mapping[str, Any]) -> list[str]:
    """The devices of the house that a service call writes to."""
    if domain == "weather" or service == "update_entity":
        return []  # these only read
    targets = data.get("entity_id") or []
    if isinstance(targets, str):
        targets = [targets]
    return [
        f"{domain}.{service} {entity}"
        for entity in targets
        if ".sim_" in entity or entity in (EXPORT_LIMIT, "all")
    ]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register the actions that bend reality."""
    # Every write, for the smoke test. Saved, so that what is written while Home
    # Assistant stops is still there to read after the next start.
    store: Store[dict[str, list[str]]] = Store(hass, 1, f"{DOMAIN}.writes")
    saved = await store.async_load()
    log: list[str] = list(saved["writes"]) if saved else []

    @callback
    def note(event: Event) -> None:
        call = event.data
        data = call.get("service_data") or {}
        lines = written(call["domain"], call["service"], data)
        if not lines:
            return
        log.extend(f"{dt_util.now():%H:%M:%S} {line}" for line in lines)
        store.async_delay_save(lambda: {"writes": list(log)}, 1)

    async def writes(_call: ServiceCall) -> ServiceResponse:
        return {"writes": list(log)}

    hass.bus.async_listen(EVENT_CALL_SERVICE, note)
    hass.services.async_register(
        DOMAIN, "writes", writes, supports_response=SupportsResponse.ONLY
    )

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
