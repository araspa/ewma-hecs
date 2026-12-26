# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Numbers: how much charge to keep, and how full each car should be."""

from __future__ import annotations

from math import isfinite
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_GUST_WEATHER,
    CONF_STORM,
    CONF_WARNING_ENTITIES,
    DOMAIN,
    GOAL_STEP,
)
from .coordinator import HecsConfigEntry, HecsCoordinator
from .devices import Car
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 1


def _percent(key: str, low: float) -> NumberEntityDescription:
    return NumberEntityDescription(
        key=key,
        device_class=NumberDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        native_min_value=low,
        native_max_value=100,
        native_step=1,
    )


def _drop_stale_grid_limits(hass: HomeAssistant, hub: HecsCoordinator) -> None:
    """Forget the grid limit of a car that HECS can only watch.

    It was made up to 2.1.10 and can do nothing. It comes back with the car's
    control or timer.
    """
    registry = er.async_get(hass)
    for car in hub.cars.values():
        if car.controllable or car.has_timer:
            continue
        unique = f"{hub.config_entry.entry_id}_{car.key}_grid_limit"
        if entity_id := registry.async_get_entity_id("number", DOMAIN, unique):
            registry.async_remove(entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the numbers."""
    hub = entry.runtime_data
    _drop_stale_grid_limits(hass, hub)
    entities: list[Any] = []
    if hub.has_battery:
        low = max(hub.min_soc, 5.0)
        entities.append(Level(hub, _percent("reserve", low), "reserve_soc"))
        storm = (CONF_STORM, CONF_WARNING_ENTITIES, CONF_GUST_WEATHER)
        if any(hub.options.get(key) for key in storm):
            entities.append(Level(hub, _percent("storm_reserve", low), "storm_soc"))
    entities += [CarTarget(hub, c) for c in hub.cars.values()]
    entities += [
        GridLimit(hub, c) for c in hub.cars.values() if c.controllable or c.has_timer
    ]
    if hub.has_battery:  # v2 X2
        entities.append(BatteryGoal(hub))
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class _Number(HecsEntity, NumberEntity):
    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    @staticmethod
    def real(value: float) -> float:
        """The value, when it is one HECS can calculate with.

        Home Assistant's own check of the lowest and highest value lets "nan" pass.
        """
        if not isfinite(value):
            raise ServiceValidationError("Please give a normal number")
        return value

    def saved(self) -> None:
        """Tell everybody."""
        self.async_write_ha_state()
        self.hub.save_soon()
        self.hub.replan()


class Level(_Number):
    """A battery level of the house."""

    def __init__(
        self, hub: HecsCoordinator, description: NumberEntityDescription, field: str
    ) -> None:
        """Keep the name of the setting."""
        super().__init__(hub, description)
        self.field = field

    @property
    def native_value(self) -> float:
        """The level."""
        return float(getattr(self.hub, self.field))

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        setattr(self.hub, self.field, self.real(value))
        self.saved()


class CarTarget(_Number):
    """How full a car should be."""

    def __init__(self, hub: HecsCoordinator, car: Car) -> None:
        """Keep the car."""
        super().__init__(hub, _percent("car_target", 20), car.key, car.name)
        self.car = car

    @property
    def native_value(self) -> float:
        """The level."""
        return self.car.target_soc

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        self.car.target_soc = self.real(value)
        self.saved()


GRID_LIMIT = NumberEntityDescription(
    key="grid_limit",
    device_class=NumberDeviceClass.BATTERY,
    native_unit_of_measurement=PERCENTAGE,
    native_min_value=20,
    native_max_value=100,
    native_step=5,
)


class GridLimit(_Number):
    """How full bought power may fill a car. Spare sun goes on to the target."""

    def __init__(self, hub: HecsCoordinator, car: Car) -> None:
        """Keep the car."""
        super().__init__(hub, GRID_LIMIT, car.key, car.name)
        self.car = car

    @property
    def native_value(self) -> float:
        """The level."""
        return self.car.grid_soc

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        self.car.grid_soc = self.real(value)
        self.saved()


# ------------------------------------------------------------------ v2 X2
# Every day, be at least this full by the goal time. 0 means no goal.

GOAL = NumberEntityDescription(
    key="battery_goal",
    device_class=NumberDeviceClass.BATTERY,
    native_unit_of_measurement=PERCENTAGE,
    native_min_value=0,
    native_max_value=100,
    native_step=GOAL_STEP,
)


class BatteryGoal(_Number):
    """The daily battery goal."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Read and write the goal kept by the planning extras."""
        super().__init__(hub, GOAL)

    @property
    def native_value(self) -> float:
        """The level."""
        return self.hub.foresight.goal

    async def async_set_native_value(self, value: float) -> None:
        """Change it."""
        self.hub.foresight.restore_settings({"goal": self.real(value)})
        self.saved()
