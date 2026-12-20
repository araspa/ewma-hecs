# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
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
    entities: list[Any] = [
        ReadyBy(hub, c) for c in hub.cars.values() if c.controllable or c.has_timer
    ]
    if hub.has_battery:  # v2 X2
        entities.append(GoalBy(hub))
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


# ------------------------------------------------------------------ v2 X2
# The time of day the daily battery goal is for.

GOAL_BY_DESC = TimeEntityDescription(key="battery_goal_by")


class GoalBy(HecsEntity, TimeEntity):
    """When the battery should reach its daily goal."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Read and write the time kept by the planning extras."""
        super().__init__(hub, GOAL_BY_DESC)

    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    @property
    def native_value(self) -> time:
        """The time."""
        return self.hub.foresight.goal_by

    async def async_set_value(self, value: time) -> None:
        """Change it."""
        self.hub.foresight.goal_by = value.replace(second=0, microsecond=0)
        self.async_write_ha_state()
        self.hub.save_soon()
        self.hub.replan()
