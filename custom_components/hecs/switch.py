# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Switches: the master switch and what HECS is allowed to do."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HecsConfigEntry, HecsCoordinator
from .core.planner import CHARGE, EXPORT
from .entity import HecsEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class HecsSwitch(SwitchEntityDescription):
    """A switch and the setting it changes."""

    field: str
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True


SWITCHES: tuple[HecsSwitch, ...] = (
    HecsSwitch(key="control", field="control"),
    HecsSwitch(
        key="grid_charging",
        field="allow_grid_charge",
        when=lambda h: (
            h.has_battery and (h.inverter.preset is None or h.inverter.can(CHARGE))
        ),
    ),
    HecsSwitch(
        key="protect_peak",
        field="protect_peak",
        when=lambda h: (
            h.has_battery and (h.inverter.preset is None or h.inverter.can(CHARGE))
        ),
    ),
    HecsSwitch(
        key="battery_export",
        field="allow_export",
        when=lambda h: h.has_battery and h.inverter.can(EXPORT),
    ),
)


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches."""
    hub = entry.runtime_data
    async_add_entities(Switch(hub, d) for d in SWITCHES if d.when(hub))


class Switch(HecsEntity, SwitchEntity):
    """One setting."""

    entity_description: HecsSwitch

    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    @property
    def is_on(self) -> bool:
        """The setting."""
        return bool(getattr(self.hub, self.entity_description.field))

    async def async_turn_on(self, **_kwargs: Any) -> None:
        """Allow it."""
        self._set(value=True)

    async def async_turn_off(self, **_kwargs: Any) -> None:
        """Stop it."""
        self._set(value=False)

    def _set(self, *, value: bool) -> None:
        if value and self.entity_description.key == "control" and self.hub.watch_only:
            raise HomeAssistantError(
                "HECS is set to watch only. Turn Watch only off under Settings, "
                "Your house, to let it take control."
            )
        if self.entity_description.key == "control":
            self.hub.guard.manual_control()
        setattr(self.hub, self.entity_description.field, value)
        self.async_write_ha_state()
        self.hub.save_soon()
        self.hub.replan()
