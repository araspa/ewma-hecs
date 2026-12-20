# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Shared set-up for the always-on, top saving and replay tests."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import House


def saved_day(day: date, **values: Any) -> list[HourRow]:
    """A finished day as it was saved."""
    start = dt_util.start_of_local_day(day)
    end = dt_util.start_of_local_day(day + timedelta(days=1))
    count = round((end.timestamp() - start.timestamp()) / 3600)
    first = int(start.timestamp())
    return [
        HourRow(ts=first + i * 3600, seconds=3600.0, **values) for i in range(count)
    ]


def saved_days(last: date, count: int, **values: Any) -> list[HourRow]:
    """`count` finished days up to and including `last`."""
    rows: list[HourRow] = []
    for back in range(count - 1, -1, -1):
        rows += saved_day(last - timedelta(days=back), **values)
    return rows


def nights(last: date, *kws: float) -> list[list[Any]]:
    """Closed nights in the stored form, the last one on `last`."""
    first = last - timedelta(days=len(kws) - 1)
    return [[(first + timedelta(days=i)).isoformat(), kw] for i, kw in enumerate(kws)]


async def restart_with(
    house: House,
    storage: dict[str, Any],
    *,
    rows: list[HourRow] | None = None,
    store: dict[str, Any] | None = None,
    drop: tuple[str, ...] = (),
    parts: list[Any] | None = None,
    **options: Any,
) -> None:
    """Start once, change what is on disk, then start again from it."""
    entry = await house.start(options, parts)
    hass = house.hass
    assert await hass.config_entries.async_unload(entry.entry_id)
    if rows is not None:
        storage[f"{DOMAIN}.{entry.entry_id}.history"]["data"]["rows"] = [
            r.dump() for r in rows
        ]
    data = storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    for key in drop:
        data.pop(key, None)
    data.update(store or {})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def reload(house: House) -> None:
    """Stop and start again from what was saved."""
    assert house.entry is not None
    hass = house.hass
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def notes(hass: HomeAssistant) -> dict[str, str]:
    """The notifications on screen in Home Assistant."""
    return {
        key: value["message"]
        for key, value in persistent_notification._async_get_or_create_notifications(
            hass
        ).items()
    }
