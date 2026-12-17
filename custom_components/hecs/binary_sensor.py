"""Binary sensors, useful as triggers for your own automations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_SOLAR_STRINGS
from .coordinator import HecsConfigEntry, HecsCoordinator
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HecsBinary(BinarySensorEntityDescription):
    """A yes or no, and how to find out."""

    value: Callable[[HecsCoordinator], bool | None]
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True


BINARY: tuple[HecsBinary, ...] = (
    HecsBinary(key="cheap_power", value=lambda h: h.data.cheap),
    HecsBinary(
        key="battery_runs_low",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda h: h.data.runs_low_at is not None,
        when=lambda h: h.has_battery,
    ),
    HecsBinary(
        key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h: bool(h.data.problems),
    ),
    HecsBinary(
        key="panel_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda h: "panels" in h.data.problems,
        when=lambda h: bool(h.options.get(CONF_SOLAR_STRINGS)),
    ),
    HecsBinary(
        key="solar_limited",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h: h.data.throttled,
        when=lambda h: h.has_solar,
    ),
)

RUNNING = BinarySensorEntityDescription(
    key="running", device_class=BinarySensorDeviceClass.RUNNING
)


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors."""
    hub = entry.runtime_data
    entities: list[Any] = [Binary(hub, d) for d in BINARY if d.when(hub)]
    entities += [
        Running(hub, key, name) for key, (name, _, _) in hub.appliances.items()
    ]
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class Binary(HecsEntity, BinarySensorEntity):
    """A yes or no about the house."""

    entity_description: HecsBinary

    @property
    def is_on(self) -> bool | None:
        """The answer."""
        return self.entity_description.value(self.hub)


class Running(HecsEntity, BinarySensorEntity):
    """Whether an appliance is running."""

    def __init__(self, hub: HecsCoordinator, part: str, name: str) -> None:
        """Keep the tracker."""
        super().__init__(hub, RUNNING, part, name)
        self.tracker = hub.appliances[part][2]

    @property
    def is_on(self) -> bool:
        """Running now."""
        return self.tracker.running_since is not None
