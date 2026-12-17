"""Times: when each car has to be ready."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HecsConfigEntry, HecsCoordinator
from .devices import Car
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 1

READY = TimeEntityDescription(key="ready_by")


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one per car."""
    hub = entry.runtime_data
    entities: list[Any] = [ReadyBy(hub, c) for c in hub.cars.values() if c.controllable]
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class ReadyBy(HecsEntity, TimeEntity):
    """When this car has to be ready."""

    def __init__(self, hub: HecsCoordinator, car: Car) -> None:
        """Keep the car."""
        super().__init__(hub, READY, car.key, car.name)
        self.car = car

    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    @property
    def native_value(self) -> time:
        """The time."""
        return self.car.ready_by

    async def async_set_value(self, value: time) -> None:
        """Change it."""
        self.car.ready_by = value
        self.async_write_ha_state()
        self.hub.save_soon()
        self.hub.replan()
