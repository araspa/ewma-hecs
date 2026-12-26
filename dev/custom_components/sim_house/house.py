# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Connects the numbers in `model.py` to Home Assistant."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .model import House

DOMAIN = "sim_house"
LEVELS = ("soc", "car_soc", "indoor", "tank")
# The owner's export limit is a Home Assistant helper, but it is the house's too.
EXPORT_LIMIT = "input_number.demo_export_limit"


class SimHouse:
    """The running house and the entities that watch it."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Stand it where Home Assistant says home is."""
        self.hass = hass
        self.model = House(hass.config.latitude, hass.config.longitude)
        self.listeners: list[Callable[[], None]] = []
        self.last: datetime | None = None
        self.store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)

    async def async_load(self) -> None:
        """A restart of Home Assistant does not change a real house either."""
        saved = await self.store.async_load() or {}
        for key, value in (saved.get("switches") or {}).items():
            if hasattr(self.model.switches, key):
                setattr(self.model.switches, key, value)
        for key in LEVELS:
            if key in saved:
                setattr(self.model, key, saved[key])

    def _dump(self) -> dict[str, Any]:
        levels = {key: getattr(self.model, key) for key in LEVELS}
        return {**levels, "switches": asdict(self.model.switches)}

    def start(self, every: timedelta) -> CALLBACK_TYPE:
        """Let time pass."""
        return async_track_time_interval(self.hass, self._tick, every)

    @callback
    def _tick(self, now: datetime) -> None:
        self.tick(dt_util.as_local(now))

    def _export_kw(self) -> float | None:
        """The export limit set on the house, if there is one to read."""
        state = self.hass.states.get(EXPORT_LIMIT)
        if state is None:
            return None
        try:
            return float(state.state) / 1000
        except ValueError:
            return None  # unknown or unavailable

    @callback
    def tick(self, now: datetime) -> None:
        """Catch up to now and tell everyone."""
        gap = (now - self.last).total_seconds() if self.last else 0.0
        self.last = now
        self.model.export_kw = self._export_kw()
        self.model.step(now, min(max(gap, 0.0), 300.0))
        self.store.async_delay_save(self._dump, 2)
        for listener in self.listeners:
            listener()


class SimEntity(Entity):
    """An entity with a fixed id, so the demo settings can name it."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, sim: SimHouse, device: str, key: str, name: str) -> None:
        """Belong to the inverter, the charger or the house."""
        self.sim = sim
        self._attr_unique_id = f"{DOMAIN}_{key}"
        self.entity_id = f"{self.platform_domain}.sim_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device)},
            name=f"Simulated {device}",
            manufacturer="Pretend Co",
        )

    platform_domain = "sensor"

    async def async_added_to_hass(self) -> None:
        """Follow the house."""
        self.sim.listeners.append(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self.sim.listeners.remove(self.async_write_ha_state)
        )
