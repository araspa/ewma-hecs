# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How often the long history is written, and what a power cut leaves of it."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

import pytest
from homeassistant.helpers.storage import Store

from custom_components.hecs import coordinator
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .insight_helpers import restart_with, saved_days
from .test_audit_coord_life import crash, start_again, stop

TUESDAY = date(2026, 6, 9)
ONE_AM = int(at("2026-06-10T01:00:00+10:00").timestamp())
JUNE_1 = int(at("2026-06-01T00:00:00+10:00").timestamp())


@pytest.fixture(autouse=True)
def _short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Save every 5 minutes instead of every 15, to keep the runs short."""
    monkeypatch.setattr(coordinator, "SAVE_EVERY_S", 300)


async def begin(house: House, storage: dict[str, Any]) -> tuple[str, str]:
    """A house with three finished days on disk. Returns the names of its two files."""
    rows = saved_days(TUESDAY, 3, load=1.0, grid_in=1.0, cost=0.3)
    await restart_with(house, storage, rows=rows)
    assert house.entry
    name = f"{DOMAIN}.{house.entry.entry_id}"
    return name, f"{name}.history"


def filed(storage: dict[str, Any], name: str) -> dict[int, float]:
    """The hours in the long file, with the measured seconds of each."""
    return {row[0]: row[11] for row in storage[name]["data"]["rows"]}


def older_hours(house: House, start: int, count: int) -> list[HourRow]:
    """Put hours in the history that no file holds yet, as a fill from the past does."""
    rows = [
        HourRow(ts=start + i * 3600, load=0.5, seconds=3600.0) for i in range(count)
    ]
    house.hub.ledger.rows.update({row.ts: row for row in rows})
    return rows


async def test_platform_05_an_unchanged_past_is_not_written_again(
    house: House, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The long history file is left alone while only the current hour is new.

    Saves come every 5 minutes here, so 22 minutes hold at least three of them. The
    three finished days on disk do not change in that time.
    """
    name, long = await begin(house, hass_storage)
    writes: Counter[str] = Counter()
    real = Store.async_save

    async def save(self: Store[Any], data: Any) -> None:
        writes[self.key] += 1
        await real(self, data)

    monkeypatch.setattr(Store, "async_save", save)
    await house.minutes(22)
    assert writes[name] >= 3  # control: the regular saves did happen
    assert writes[long] == 0


@pytest.mark.parametrize("restart", [False, True])
async def test_platform_05_a_power_cut_loses_no_more_than_one_wait(
    house: House, hass_storage: dict[str, Any], restart: bool
) -> None:
    """After a power cut only what came after the last regular save is missing.

    HECS measures for 20 minutes and saves every 5, so at least 15 minutes of the hour
    are on disk, less one 30 second reading at each start. A normal restart after 8
    minutes changes nothing about that.
    """
    await begin(house, hass_storage)
    await house.minutes(8)
    if restart:
        await stop(house)
        await start_again(house)
    await house.minutes(12)
    await crash(house, hass_storage)
    await start_again(house)
    rows = house.hub.ledger.rows
    first = ONE_AM - 73 * 3600  # Sunday 00:00
    assert [ts for ts in rows if ts < ONE_AM - 3600] == [
        first + i * 3600 for i in range(72)
    ]
    assert all(rows[first + i * 3600].seconds == 3600 for i in range(72))
    assert 14 * 60 <= rows[ONE_AM].seconds <= 20 * 60


@pytest.mark.parametrize("failed", [False, True])
async def test_platform_05_a_day_of_new_hours_reaches_the_long_file(
    house: House, hass_storage: dict[str, Any], failed: bool
) -> None:
    """Twenty-four new hours are filed, and outlive a power cut if that write failed.

    Home Assistant logs a failed write and goes on. Before, the next save put it right.
    """
    _, long = await begin(house, hass_storage)
    hub = house.hub
    new = older_hours(house, JUNE_1, 24)
    new[5].price_in, new[5].price_out = 0.31, 0.04
    hub.ledger.kept_s[new[5].ts] = hub.ledger.live_s[new[5].ts] = 3600.0
    if failed:
        real = hub.history_store.async_save

        async def full_disk(_data: Any) -> None:
            """What a write that failed looks like from here."""

        hub.history_store.async_save = full_disk  # type: ignore[method-assign]
        await hub.async_save()
        hub.history_store.async_save = real  # type: ignore[method-assign]
        assert len(filed(hass_storage, long)) == 72
    await hub.async_save()
    if not failed:
        assert len(filed(hass_storage, long).keys() & {r.ts for r in new}) == 24
    await crash(house, hass_storage)
    await start_again(house)
    ledger = house.hub.ledger
    assert [ledger.rows.get(row.ts) for row in new] == new
    assert ledger.kept_s[new[5].ts] == ledger.live_s[new[5].ts] == 3600
    assert list(ledger.rows) == sorted(ledger.rows)


async def test_platform_05_an_older_reading_of_an_hour_does_not_win(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Of an hour that is in both files, the one measured for longer is kept.

    The long file holds a full first hour and 10 minutes of the second one. The other
    file holds 1 minute of the first hour and 20 minutes of the second one.
    """
    first, second = saved_days(TUESDAY, 1, load=1.0)[:2]
    second.seconds = 600.0
    short = HourRow(ts=first.ts, load=0.1, seconds=60.0)
    long = HourRow(ts=second.ts, load=0.3, seconds=1200.0)
    waiting = {"rows": [short.dump(), long.dump()], "kept_s": {}}
    await restart_with(
        house, hass_storage, rows=[first, second], store={"new_hours": waiting}
    )
    rows = house.hub.ledger.rows
    assert (rows[first.ts], rows[second.ts]) == (first, long)


async def test_platform_05_a_normal_stop_writes_the_long_file(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A normal stop leaves every hour in the long file, the current one too."""
    _, long = await begin(house, hass_storage)
    await house.minutes(5)
    await stop(house)
    assert len(filed(hass_storage, long)) >= 73
    assert filed(hass_storage, long)[ONE_AM] == pytest.approx(300, abs=61)
