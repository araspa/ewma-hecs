# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Buttons for doing something right now."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HecsConfigEntry, HecsCoordinator
from .core.planner import CHARGE
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class HecsButton(ButtonEntityDescription):
    """A button and what it does."""

    press: Callable[[HecsCoordinator, str], Awaitable[None]]
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True


async def _replan(hub: HecsCoordinator, _part: str) -> None:
    hub.replan()


BUTTONS: tuple[HecsButton, ...] = (
    HecsButton(key="back_to_auto", press=lambda h, _p: h.async_back_to_auto()),
    HecsButton(
        key="charge_battery",
        press=lambda h, _p: h.async_charge_battery(100, None, 12),
        when=lambda h: h.has_battery and h.inverter.can(CHARGE),
    ),
    HecsButton(key="replan", press=_replan, entity_category=EntityCategory.DIAGNOSTIC),
    # v2 X1
    HecsButton(
        key="test_control",
        press=lambda h, _p: h.guard.async_test(),
        when=lambda h: h.has_battery,
    ),
    HecsButton(
        key="stop_test",
        press=lambda h, _p: h.guard.async_stop_test(),
        when=lambda h: h.has_battery,
    ),
    HecsButton(
        key="take_back",
        press=lambda h, _p: h.guard.async_take_back(),
        when=lambda h: h.has_battery,
    ),
    HecsButton(
        key="try_control",
        press=lambda h, _p: h.guard.async_try(),
        when=lambda h: h.has_battery,
    ),
    HecsButton(
        key="end_trial",
        press=lambda h, _p: h.guard.async_end_trial(),
        when=lambda h: h.has_battery,
    ),
    # v2 N: only notifies, so it works in Watch only and changes nothing.
    HecsButton(
        key="send_test_alert",
        press=lambda h, _p: h.push.async_test(),
        entity_category=EntityCategory.CONFIG,
    ),
)
RUN_NOW = HecsButton(key="run_now", press=lambda h, p: h.async_run_load(p, None))
CHARGE_NOW = HecsButton(
    key="charge_now", press=lambda h, p: h.async_charge_car(p, None)
)


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    hub = entry.runtime_data
    entities: list[Any] = [Button(hub, d) for d in BUTTONS if d.when(hub)]
    entities += [
        Button(hub, CHARGE_NOW, c.key, c.name)
        for c in hub.cars.values()
        if c.controllable
    ]
    entities += [
        Button(hub, RUN_NOW, x.key, x.name)
        for x in hub.loads.values()
        if x.controllable
    ]
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class Button(HecsEntity, ButtonEntity):
    """One button."""

    entity_description: HecsButton

    @property
    def available(self) -> bool:
        """Always there, also when the meters are not."""
        return True

    async def async_press(self) -> None:
        """Do it."""
        await self.entity_description.press(self.hub, self.part)
