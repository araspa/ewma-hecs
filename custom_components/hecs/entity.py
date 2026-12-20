# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Shared entity code."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME
from .coordinator import HecsCoordinator

if TYPE_CHECKING:
    from homeassistant.helpers.entity import Entity

REPO = "https://github.com/araspa/ewma-hecs"


class HecsEntity(CoordinatorEntity[HecsCoordinator]):
    """An entity of the house, or of one car, load or appliance."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hub: HecsCoordinator,
        description: EntityDescription,
        part: str | None = None,
        part_name: str | None = None,
    ) -> None:
        """Set the ids. `part` is the subentry id of a car, load or appliance."""
        super().__init__(hub)
        self.entity_description = description
        self.hub = hub
        self.part = part or ""
        entry_id = hub.config_entry.entry_id
        middle = f"_{part}" if part else ""
        self._attr_unique_id = f"{entry_id}{middle}_{description.key}"
        self._attr_translation_key = description.translation_key or description.key
        if part:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry_id}_{part}")},
                name=part_name,
                manufacturer=NAME,
            )
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry_id)},
                name="HECS",
                manufacturer=NAME,
                model="Home energy manager",
                entry_type=DeviceEntryType.SERVICE,
                configuration_url=REPO,
            )


def parts(
    hub: HecsCoordinator, entities: list[Entity]
) -> Iterator[tuple[str | None, list[Entity]]]:
    """Group entities by the subentry they belong to."""
    groups: dict[str | None, list[Entity]] = {}
    for entity in entities:
        key = getattr(entity, "part", "") or None
        groups.setdefault(key, []).append(entity)
    yield from groups.items()
