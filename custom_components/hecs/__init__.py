# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""EWMA + HECS: a home energy manager that learns your house."""

from __future__ import annotations

import logging

from homeassistant.components import persistent_notification
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.hass_dict import HassKey

from . import assist, dashboard, home, support
from .alerts import Alerts
from .bootstrap import async_backfill
from .care import NOT_BACK
from .const import DOMAIN
from .coordinator import HAND_BACK, HecsConfigEntry, HecsCoordinator
from .second_opinion import SecondOpinion
from .services import async_register

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Kept after an unload, because only a removal has to stop the cars and loads.
STOPPED: HassKey[dict[str, HecsCoordinator]] = HassKey(f"{DOMAIN}_stopped")

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]


async def async_setup(hass: HomeAssistant, _config: ConfigType) -> bool:
    """Register the actions once."""
    await dashboard.async_install(hass)
    await home.async_install(hass)
    async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HecsConfigEntry) -> bool:
    """Start running the house."""
    coordinator = HecsCoordinator(hass, entry)
    for car in coordinator.cars.values():
        if unwatch := car.watch_arrival():
            entry.async_on_unload(unwatch)
    has_history = await coordinator.async_load()
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        # It is tried again from the start, so do not keep the battery meanwhile.
        await coordinator.async_close()
        raise
    if unwatch := coordinator.watch_grid():
        entry.async_on_unload(unwatch)
    persistent_notification.async_dismiss(hass, NOT_BACK)  # somebody is back
    if not coordinator.battery.owned:  # else it stays until the battery is normal
        persistent_notification.async_dismiss(hass, HAND_BACK)
    entry.runtime_data = coordinator
    hass.data.setdefault(STOPPED, {}).pop(entry.entry_id, None)

    async def stop(_event: Event) -> None:
        await coordinator.async_close()

    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, stop))
    entry.async_on_unload(entry.add_update_listener(_reload))
    support.install(coordinator)
    Alerts(coordinator).start()
    entry.async_on_unload(assist.async_start(hass))
    coordinator.offer_ai_setup()
    if coordinator.ai_entity:
        SecondOpinion(coordinator, coordinator.ai_entity).start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def catch_up() -> None:
        """Fill in the past once: first the meters, then the verdict on each day."""
        if not has_history:
            await async_backfill(coordinator)
        if await coordinator.async_catch_up():
            coordinator.async_update_listeners()
        # v2 Y2: what the plan would have saved over the weeks just read
        await coordinator.insight.async_replay()

    entry.async_create_background_task(hass, catch_up(), "hecs_catch_up")
    return True


async def _reload(hass: HomeAssistant, entry: HecsConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _stop_devices(coordinator: HecsCoordinator) -> None:
    """Stop the cars and loads. A device that fails never holds up the rest."""
    try:
        await coordinator.async_stop_devices()
    except Exception as err:
        _LOGGER.warning("Could not stop every car and load: %s", err)


async def async_unload_entry(hass: HomeAssistant, entry: HecsConfigEntry) -> bool:
    """Stop, and hand the battery back to the inverter."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    coordinator = entry.runtime_data
    if entry.disabled_by:
        await _stop_devices(coordinator)
    await coordinator.async_close()
    hass.data.setdefault(STOPPED, {})[entry.entry_id] = coordinator
    return True


async def async_remove_entry(hass: HomeAssistant, entry: HecsConfigEntry) -> None:
    """Stop what is still running, and delete everything that was learned."""
    if coordinator := hass.data.get(STOPPED, {}).pop(entry.entry_id, None):
        await _stop_devices(coordinator)
    await dashboard.async_resources(hass, None)
    if nav := hass.data.get(home.NAV):
        await nav.store.async_remove()
        hass.data.pop(dashboard.APP_PATH, None)
    for suffix in ("", ".history", ".days"):
        store: Store[dict[str, object]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}{suffix}"
        )
        await store.async_remove()
    for key in ("sums", "battery_sign", "inverter", "export_limit"):
        ir.async_delete_issue(hass, DOMAIN, key)
