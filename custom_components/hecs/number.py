"""Numbers: how much charge to keep, and how full each car should be."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_MIN_SOC, CONF_STORM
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


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the numbers."""
    hub = entry.runtime_data
    entities: list[Any] = []
    if hub.has_battery:
        low = max(float(hub.options.get(CONF_MIN_SOC) or 10), 5.0)
        entities.append(Level(hub, _percent("reserve", low), "reserve_soc"))
        if hub.options.get(CONF_STORM):
            entities.append(Level(hub, _percent("storm_reserve", low), "storm_soc"))
    entities += [CarTarget(hub, c) for c in hub.cars.values()]
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class _Number(HecsEntity, NumberEntity):
    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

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
        setattr(self.hub, self.field, value)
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
        self.car.target_soc = value
        self.saved()
