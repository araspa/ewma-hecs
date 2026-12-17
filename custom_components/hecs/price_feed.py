"""Coming prices that Home Assistant's own integrations only give through an action."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import aiohttp
import probatio as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .prices import Table, parse_table

_LOGGER = logging.getLogger(__name__)

EVERY_S = 3600
RETRY_S = 600
WAIT_S = 60  # the other integration may still be starting
TIMEOUT_S = 30  # the battery must not wait for a slow price service
NORDPOOL_ZONE = "Europe/Oslo"  # its price day, wherever the house is


@dataclass
class PriceFeed:
    """Asks one price entity's own integration for the hours ahead."""

    hass: HomeAssistant
    entity_id: str | None
    table: Table = field(default_factory=list)
    _due: float = 0.0

    async def async_refresh(self, now: float) -> None:
        """Ask again when it is time. Old prices stay when there is no answer."""
        if not self.entity_id or now < self._due:
            return
        entry = er.async_get(self.hass).async_get(self.entity_id)
        ask = {"nordpool": self._nordpool, "tibber": self._tibber}.get(
            entry.platform if entry else ""
        )
        if entry is None or ask is None:
            self._due = now + EVERY_S
            return
        try:
            async with asyncio.timeout(TIMEOUT_S):
                found = await ask(entry)
        except (
            HomeAssistantError,
            aiohttp.ClientError,
            TimeoutError,
            vol.Invalid,
            ValueError,
            TypeError,
            AttributeError,
        ) as err:
            _LOGGER.debug("No coming prices from %s: %s", entry.platform, err)
            self._due = now + RETRY_S
            return
        if found is None:
            self._due = now + WAIT_S
            return
        self.table = found or self.table
        self._due = now + (EVERY_S if found else RETRY_S)

    async def _ask(self, domain: str, service: str, data: dict[str, Any]) -> Any:
        return await self.hass.services.async_call(
            domain, service, data, blocking=True, return_response=True
        )

    async def _nordpool(self, entry: er.RegistryEntry) -> Table | None:
        if not self.hass.services.has_service("nordpool", "get_prices_for_date"):
            return None
        zone = await dt_util.async_get_time_zone(NORDPOOL_ZONE)
        today = dt_util.utcnow().astimezone(zone).date()
        area = entry.unique_id.partition("-")[0]
        table: Table = []
        for day in (today, today + timedelta(days=1)):
            try:
                answer = await self._ask(
                    "nordpool",
                    "get_prices_for_date",
                    {
                        "config_entry": entry.config_entry_id,
                        "date": day.isoformat(),
                        "areas": [area],
                    },
                )
            except HomeAssistantError:
                if not table:
                    raise
                # Today is still right. Keep what is already known of tomorrow.
                end = max(row[1] for row in table)
                table += [row for row in self.table if row[0] >= end]
                break
            # The action answers for each MWh, the sensor for each kWh.
            table += parse_table(answer, 0.001)
        return sorted(table)

    async def _tibber(self, entry: er.RegistryEntry) -> Table | None:
        if not self.hass.services.has_service("tibber", "get_prices"):
            return None
        start = dt_util.start_of_local_day()
        answer = await self._ask(
            "tibber",
            "get_prices",
            {
                "start": start.isoformat(),
                "end": (start + timedelta(days=2)).isoformat(),
            },
        )
        homes = (answer or {}).get("prices") or {}
        if len(homes) > 1:
            devices = dr.async_get(self.hass)
            device = devices.async_get(entry.device_id) if entry.device_id else None
            homes = {k: v for k, v in homes.items() if device and k == device.name}
        return parse_table(homes)
