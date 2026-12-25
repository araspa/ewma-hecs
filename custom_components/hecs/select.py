# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Selects: what each car and load may do, and who is home."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import HOUSE_MODES
from .coordinator import HecsConfigEntry, HecsCoordinator
from .core import ev, loads
from .devices import Car, Load
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 1

HOUSE = SelectEntityDescription(key="household", options=list(HOUSE_MODES))
CAR_MODE = SelectEntityDescription(key="car_mode", options=list(ev.MODES))
LOAD_MODE = SelectEntityDescription(key="load_mode", options=list(loads.MODES))


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the selects."""
    hub = entry.runtime_data
    entities: list[Any] = [Household(hub, HOUSE)]
    entities += [
        CarMode(hub, CAR_MODE, c)
        for c in hub.cars.values()
        if c.controllable or c.has_timer
    ]
    entities += [
        LoadMode(hub, LOAD_MODE, x) for x in hub.loads.values() if x.controllable
    ]
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class _Select(HecsEntity, SelectEntity):
    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    async def async_select_option(self, option: str) -> None:
        """Remember the choice and plan again."""
        self.choose(option)
        self.async_write_ha_state()
        self.hub.save_soon()
        self.hub.replan()

    def choose(self, option: str) -> None:
        """Apply the choice."""
        raise NotImplementedError


class Household(_Select):
    """Normal, away or guests."""

    @property
    def current_option(self) -> str:
        """Who is home."""
        return self.hub.house

    def choose(self, option: str) -> None:
        """Change it."""
        self.hub.house = option


class CarMode(_Select):
    """How one car may charge."""

    def __init__(
        self, hub: HecsCoordinator, description: SelectEntityDescription, car: Car
    ) -> None:
        """Keep the car."""
        super().__init__(hub, description, car.key, car.name)
        self.car = car
        if not car.controllable:  # a timer takes a booking, but starts nothing now
            self._attr_options = [m for m in ev.MODES if m != ev.NOW]

    @property
    def current_option(self) -> str:
        """The mode."""
        return self.car.mode

    def choose(self, option: str) -> None:
        """Change it."""
        if option == ev.NOW:
            self.car.charge_now()
        else:
            self.car.mode, self.car.before = option, None


class LoadMode(_Select):
    """When one load may run."""

    def __init__(
        self, hub: HecsCoordinator, description: SelectEntityDescription, load: Load
    ) -> None:
        """Keep the load."""
        super().__init__(hub, description, load.key, load.name)
        self.load = load

    @property
    def current_option(self) -> str:
        """The mode."""
        return self.load.mode

    def choose(self, option: str) -> None:
        """Change it."""
        self.load.mode = option
