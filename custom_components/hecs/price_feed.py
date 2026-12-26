# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Coming prices that Home Assistant's own integrations only give through an action."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from math import inf, isfinite
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from . import readings
from .const import DOMAIN
from .devices import NO_ANSWER, REFUSED
from .prices import Table, moment, parse_table

_LOGGER = logging.getLogger(__name__)

EVERY_S = 3600
# Amber's own integration asks Amber every minute. Reading its answer costs nothing.
AMBER_EVERY_S = 60
AMBER_FRESH_S = 900  # older than this, the sensor's own list is trusted again
AMBER_GONE_S = 900  # without a price for this long, the old ones are dropped
AMBER_CHANNELS = ("general", "controlled_load", "feed_in")
RETRY_S = 600
WAIT_S = 60  # the other integration may still be starting
TIMEOUT_S = 30  # the battery must not wait for a slow price service
NORDPOOL_ZONE = "Europe/Oslo"  # its price day, wherever the house is
SELLING_WORDS = ("export", "feed", "earn", "sell")
# What each demand window sensor of Amber last said, and when. None is a sensor that
# never said yes or no, with the time HECS first looked. In memory only: it outlives a
# reload of HECS, not a restart of Home Assistant.
DEMAND_ANSWERS: HassKey[dict[str, tuple[bool | None, float]]] = HassKey(
    f"{DOMAIN}_amber_demand"
)


@dataclass
class PriceFeed:
    """Asks one price entity's own integration for the hours ahead."""

    hass: HomeAssistant
    entity_id: str | None
    # None when what was known is too old to use. Empty when nothing was fetched.
    table: Table | None = field(default_factory=list)
    _due: float = 0.0
    _lead_until: float = 0.0
    _priced_at: float | None = None  # when Amber's sensors last gave a price
    _told: bool = False  # an error nobody expects is logged once, until it works again

    def leads(self, now: float) -> bool:
        """Whether this table beats the price list on the sensor itself.

        Amber's forecast through its action carries Amber's own better guess, so
        it wins while it is fresh.
        """
        return now < self._lead_until

    async def async_refresh(self, now: float) -> None:
        """Ask again when it is time. Old prices stay when there is no answer."""
        if not self.entity_id:
            return
        entry = er.async_get(self.hass).async_get(self.entity_id)
        if entry is not None and entry.platform == "amberelectric":
            # Read on every update, so that the last answer is known when it stops.
            amber_demand_window(self.hass, self.entity_id)
            if not self._watch_amber(entry, now):
                return
        if now < self._due:
            return
        ask = {
            "nordpool": self._nordpool,
            "tibber": self._tibber,
            "amberelectric": self._amber,
        }.get(entry.platform if entry else "")
        if entry is None or ask is None:
            self._due = now + EVERY_S
            return
        try:
            async with asyncio.timeout(TIMEOUT_S):
                found = await ask(entry)
        except (*REFUSED, *NO_ANSWER, AttributeError) as err:
            _LOGGER.debug("No coming prices from %s: %s", entry.platform, err)
            self._due = now + RETRY_S
            return
        except Exception:
            # The other integration may raise anything, and HECS must go on.
            if not self._told:
                self._told = True
                _LOGGER.exception("Asking %s for prices went wrong", entry.platform)
            self._due = now + RETRY_S
            return
        self._told = False
        if found is None:
            self._due = now + WAIT_S
            return
        self.table = found or self.table
        amber = entry.platform == "amberelectric"
        if found and amber:
            self._lead_until = now + AMBER_FRESH_S
        every = AMBER_EVERY_S if amber else EVERY_S
        self._due = now + (every if found else min(RETRY_S, every * 5))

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
            except (*REFUSED, *NO_ANSWER):
                if not table:
                    raise
                return self.table
            # The action answers for each MWh, the sensor for each kWh.
            table += parse_table(answer, 0.001)
            if day == today and table:
                # Today is right, whatever goes wrong with tomorrow. Keep what is
                # already known of tomorrow.
                end = max(row[1] for row in table)
                known = [row for row in self.table or () if row[0] >= end]
                self.table = sorted(table + known)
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

    def _watch_amber(self, entry: er.RegistryEntry, now: float) -> bool:
        """Whether to ask Amber. Drops its prices after 15 minutes without a new one.

        Amber's list is a forecast that changes all the time. Its action answers from
        memory, also when Amber itself is away, so an answer does not show that the
        prices are new. The sensors do. While they are away, the action could only
        give the same old rows again, without the price now.
        """
        site, channel = amber_site(entry)
        sensors = (
            entry.entity_id,
            amber_entity(self.hass, entry, f"{site}-current-{channel}"),
        )
        if any(readings.number(self.hass, sensor) is not None for sensor in sensors):
            self._priced_at = now
            if self.table is None:
                self.table, self._due = [], now  # back again, so ask at once
            return True
        if self._priced_at is None:
            # HECS has just started. The sensors tell when they stopped.
            states = [self.hass.states.get(sensor) for sensor in sensors if sensor]
            self._priced_at = max(
                (state.last_changed.timestamp() for state in states if state),
                default=0.0,
            )
        if now - self._priced_at >= AMBER_GONE_S:
            self.table, self._lead_until = None, 0.0
        return self.table == []  # nothing is known yet, as after a restart

    async def _amber(self, entry: er.RegistryEntry) -> Table | None:
        if not self.hass.services.has_service("amberelectric", "get_forecasts"):
            return None
        site, channel = amber_site(entry)
        if channel not in AMBER_CHANNELS:
            return []
        answer = await self._ask(
            "amberelectric",
            "get_forecasts",
            {"config_entry_id": entry.config_entry_id, "channel_type": channel},
        )
        table: Table = []
        now_row = self._amber_now(entry, site, channel)
        if now_row:
            table.append(now_row)
        for item in (answer or {}).get("forecasts") or ():
            start, end = moment(item.get("start_time")), moment(item.get("end_time"))
            price = item.get("advanced_price_predicted")
            if not _is_number(price):
                price = item.get("per_kwh")
            if start and end and end > start and _is_number(price):
                table.append((start, end, float(price)))
        return sorted(table)

    def _amber_now(
        self, entry: er.RegistryEntry, site: str, channel: str
    ) -> tuple[Any, Any, float] | None:
        """The price of the five minutes now, from the site's price sensor.

        The forecast starts with the next five minutes, and the forecast sensor shows
        that next price, so the price now has to come from the price sensor.
        """
        found = amber_entity(self.hass, entry, f"{site}-current-{channel}")
        state = self.hass.states.get(found) if found else None
        price = readings.number(self.hass, found)
        if state is None or price is None:
            return None
        start = moment(state.attributes.get("start_time"))
        end = moment(state.attributes.get("end_time"))
        return (start, end, price) if start and end and end > start else None


def _is_number(value: Any) -> bool:
    """Whether this is a real number. "nan" and "inf" are no price."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and isfinite(value)
    )


def amber_site(entry: er.RegistryEntry) -> tuple[str, str]:
    """(site, channel) of an Amber sensor. Its id is site-kind-channel."""
    site, _, rest = entry.unique_id.partition("-")
    return site, rest.rpartition("-")[2]


def amber_entity(
    hass: HomeAssistant, entry: er.RegistryEntry, unique_id: str
) -> str | None:
    """Another entity of the same Amber site, by its id."""
    registry = er.async_get(hass)
    for domain in ("sensor", "binary_sensor"):
        found = registry.async_get_entity_id(domain, "amberelectric", unique_id)
        if found:
            return found
    return None


def suggest_live(hass: HomeAssistant, source: str) -> tuple[str | None, str | None]:
    """The price entities a company's integration made: buying, then selling.

    Each integration names them its own way. A guess here only fills the form in;
    the person sees it and can change it.
    """
    registry = er.async_get(hass)
    mine = sorted(
        (
            e
            for e in registry.entities.values()
            if e.platform == source and e.disabled_by is None
        ),
        key=lambda e: e.entity_id,
    )
    if source == "amberelectric":
        return (
            _first(
                e.entity_id for e in mine if e.unique_id.endswith("-forecasts-general")
            ),
            _first(
                e.entity_id for e in mine if e.unique_id.endswith("-forecasts-feed_in")
            ),
        )
    if source == "octopus_energy":
        found = [
            e.entity_id for e in mine if e.entity_id.endswith("_current_day_rates")
        ]
    else:
        found = [
            e.entity_id
            for e in mine
            if e.domain == "sensor"
            and str(
                getattr(hass.states.get(e.entity_id), "attributes", {}).get(
                    "unit_of_measurement"
                )
                or ""
            ).endswith("/kWh")
        ]
    found.sort(key=lambda i: ("current" not in i, len(i)))
    selling = [i for i in found if any(w in i for w in SELLING_WORDS)]
    buying = [i for i in found if i not in selling]
    return _first(buying), _first(selling)


def _first(items: Any) -> str | None:
    return next(iter(items), None)


def amber_demand_window(hass: HomeAssistant, price_entity: str | None) -> bool | None:
    """Whether Amber says the network's demand window is on now. None is unknown.

    When the sensor stops answering, its last answer holds for 15 minutes. One that is
    away since the start gets the same 15 minutes, and then nobody knows. The sensor
    shows "unknown" from the start when the plan has no demand window, so there the
    answer is no, as it is for a home without Amber or without that sensor.
    """
    registry = er.async_get(hass)
    entry = registry.async_get(price_entity) if price_entity else None
    if entry is None or entry.platform != "amberelectric":
        return False
    site, _ = amber_site(entry)
    found = amber_entity(hass, entry, f"{site}-demand_window")
    sensor = registry.async_get(found) if found else None
    if sensor is None:
        return False
    answers = hass.data.setdefault(DEMAND_ANSWERS, {})
    if sensor.disabled:
        answers.pop(sensor.entity_id, None)
        return False
    now = dt_util.utcnow().timestamp()
    state = hass.states.get(sensor.entity_id)
    if state is not None and state.state in ("on", "off"):
        answers[sensor.entity_id] = (state.state == "on", now)
    elif (
        answers.setdefault(sensor.entity_id, (None, now))[0] is None
        and state is not None
        and state.state == "unknown"
    ):
        answers[sensor.entity_id] = (None, inf)  # no window, for good
    answer, said_at = answers[sensor.entity_id]
    return answer is True if now - said_at < AMBER_GONE_S else None
