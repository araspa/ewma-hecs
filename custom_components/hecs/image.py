# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The plan as a picture, so it works on any dashboard without extra cards."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity, ImageEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .chart import draw
from .coordinator import HecsConfigEntry, HecsCoordinator
from .entity import HecsEntity

PARALLEL_UPDATES = 0

PLAN = ImageEntityDescription(key="plan")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the picture."""
    async_add_entities([PlanImage(hass, entry.runtime_data)])


class PlanImage(HecsEntity, ImageEntity):
    """The plan ahead, 36 or 48 hours."""

    _attr_content_type = "image/svg+xml"

    def __init__(self, hass: HomeAssistant, hub: HecsCoordinator) -> None:
        """Start without a picture."""
        HecsEntity.__init__(self, hub, PLAN)
        ImageEntity.__init__(self, hass)
        self._drawn: bytes | None = None
        self._draw()

    def _draw(self) -> None:
        drawn = draw(
            self.hub.data.plan.slots,
            # A guessed battery level is not drawn as a forecast of it.
            has_battery=self.hub.has_battery and not self.hub._planned_blind,
            current_soc=self.hub.data.meters.soc,
            currency=self.hub.hass.config.currency,
        ).encode()
        if drawn != self._drawn:
            self._drawn = drawn
            self._attr_image_last_updated = dt_util.utcnow()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._draw()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        """The picture."""
        return self._drawn
