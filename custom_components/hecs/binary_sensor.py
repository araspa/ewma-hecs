# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Binary sensors, useful as triggers for your own automations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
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

from .const import (
    CONF_EXPORT_CONTROL,
    CONF_GUST_WEATHER,
    CONF_SOLAR_STRINGS,
    CONF_WARNING_ENTITIES,
)
from .coordinator import HecsConfigEntry, HecsCoordinator
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 0
# Said in the health text and the alert, but nothing is broken: the problem
# sensor stays off, so an automation on it is not set off by a reminder.
NOT_A_FAULT = frozenset({"untested", "phase_limit"})


@dataclass(frozen=True, kw_only=True)
class HecsBinary(BinarySensorEntityDescription):
    """A yes or no, and how to find out."""

    value: Callable[[HecsCoordinator], bool | None]
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True
    attrs: Callable[[HecsCoordinator], Mapping[str, Any]] | None = None


def _runs_low(hub: HecsCoordinator) -> bool | None:
    """Unknown without a plan or the battery level: that is not a 'no'."""
    data = hub.data
    if not data.plan.slots or data.meters.soc is None:
        return None
    return data.runs_low_at is not None


BINARY: tuple[HecsBinary, ...] = (
    HecsBinary(key="cheap_power", value=lambda h: h.data.cheap),
    HecsBinary(
        key="battery_runs_low",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=_runs_low,
        when=lambda h: h.has_battery,
    ),
    HecsBinary(
        key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h: any(k not in NOT_A_FAULT for k in h.data.problems),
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
    # v2 X1
    HecsBinary(
        key="stepped_aside",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda h: h.guard.aside_attrs()["until"] is not None,
        attrs=lambda h: h.guard.aside_attrs(),
        when=lambda h: h.has_battery,
    ),
    HecsBinary(
        key="selling_stopped",
        value=lambda h: h.guard.curtail.active,
        attrs=lambda h: h.guard.curtail_attrs(),
        when=lambda h: bool(h.options.get(CONF_EXPORT_CONTROL)),
    ),
    HecsBinary(
        key="storm_watch",
        device_class=BinarySensorDeviceClass.SAFETY,
        value=lambda h: h.guard.storm_on(),
        attrs=lambda h: h.guard.storm_attrs(),
        when=lambda h: bool(
            h.options.get(CONF_WARNING_ENTITIES) or h.options.get(CONF_GUST_WEATHER)
        ),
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

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """More detail."""
        attrs = self.entity_description.attrs
        return attrs(self.hub) if attrs else None


class Running(HecsEntity, BinarySensorEntity):
    """Whether an appliance is running."""

    def __init__(self, hub: HecsCoordinator, part: str, name: str) -> None:
        """Keep the tracker."""
        super().__init__(hub, RUNNING, part, name)
        self.tracker = hub.appliances[part][2]

    @property
    def is_on(self) -> bool | None:
        """Running now. Unknown while the plug gives no reading."""
        if self.tracker.last is None:
            return None
        return self.tracker.running_since is not None
