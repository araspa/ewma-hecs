# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: always-on use after an upgrade, after a long gap and after a new choice.

The invented home uses 0.85 kW at rest. Its own automations heat water at 3.5 kW and
charge a car at 3.3 kW at night. Each has its own power meter. HECS only watches.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import House, at, part
from .insight_helpers import nights, reload, restart_with
from .test_audit_base_a import (
    CAR,
    CAR_HOME,
    CAR_PLUG,
    CAR_WORD,
    COOL,
    DAY,
    HEATER,
    SWITCHED,
    WATCHED_CAR,
    WATER,
    begin,
    car,
    minute,
    night,
    until,
    water,
)

EVE = date(2026, 6, 9)
WEEK = (4.35,) * 7  # 0.85 kW at rest and 3.5 kW of hot water, as 2.1.10 kept it


def old_save(*kws: float) -> dict[str, Any]:
    """What 2.1.10 kept: the nights and nothing about how they were learned."""
    return {
        "insight": {
            "baseload": {"nights": nights(EVE, *kws), "hours": []},
            "rising_told": False,
            "replay_told": True,
        }
    }


def kept(house: House) -> dict[date, float]:
    """The finished nights that HECS holds, in kW."""
    return {d: round(kw, 2) for d, kw in house.hub.insight.baseload.nights.items()}


# ------------------------------------------------------------------ C1: the upgrade


async def test_lead_116_old_nights_with_watched_use_go_once(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Nights of 2.1.10 that may hold watched use are dropped once, new ones stay.

    Slow, because the sensor says nothing before three nights of three hours each.
    """
    await begin(
        house, [water(), car()], [HEATER, WATCHED_CAR], {CAR_PLUG: lambda: "on"}
    )
    entry = house.entry
    assert entry is not None
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    disk = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    disk.update(old_save(*WEEK))
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("sensor", "always_on") == STATE_UNKNOWN

    for day in (11, 12, 13):
        await house.jump(at(f"2026-06-{day}T00:58:30"))
        await until(house, "04:02")
        await house.jump(at(f"2026-06-{day}T05:01:00"))
    clean = {date(2026, 6, day): 0.85 for day in (11, 12, 13)}
    assert kept(house) == clean
    assert house.state("sensor", "always_on") == "850.0"

    await reload(house)  # nothing is dropped a second time
    assert kept(house) == clean
    assert house.state("sensor", "always_on") == "850.0"
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["insight"]
    # 2.1.10 reads these two lists, so an owner can go back to it.
    assert sorted(saved["baseload"]) == ["hours", "nights"]
    assert [row[0] for row in saved["baseload"]["nights"]] == [
        "2026-06-11",
        "2026-06-12",
        "2026-06-13",
    ]
    assert house.written() == []


@pytest.mark.parametrize(
    "parts",
    [
        pytest.param([HEATER], id="load_with_only_a_meter"),
        pytest.param([WATCHED_CAR], id="watched_car"),
    ],
)
async def test_lead_116_each_watched_device_makes_old_nights_unsure(
    house: House, hass_storage: dict[str, Any], parts: list[Any]
) -> None:
    """One watched car or load is enough: what its nights held is not known."""
    await restart_with(house, hass_storage, store=old_save(*WEEK), parts=parts)
    assert kept(house) == {}
    assert house.state("sensor", "always_on") == STATE_UNKNOWN


@pytest.mark.parametrize(
    "parts",
    [
        pytest.param([], id="no_devices"),
        pytest.param([SWITCHED], id="load_that_hecs_switches"),
        pytest.param(
            [
                part(
                    "car", "car", "Test car", {**CAR, "switch": "switch.test_charger"}
                ),
            ],
            id="car_that_hecs_switches",
        ),
        # These two stay in the figure, as they did in 2.1.10.
        pytest.param([part("load", "water", "Air con", COOL)], id="air_con"),
        pytest.param(
            [part("load", "water", "Hot water", {**WATER, "power": None})],
            id="load_without_a_meter",
        ),
    ],
)
async def test_lead_116_control_a_home_without_watched_use_keeps_its_nights(
    house: House, hass_storage: dict[str, Any], parts: list[Any]
) -> None:
    """Old nights that cannot hold watched use are good, so nobody loses a figure."""
    store = old_save(*(0.5,) * 7)
    await restart_with(house, hass_storage, store=store, parts=parts)
    assert len(kept(house)) == 7
    assert house.state("sensor", "always_on") == "500.0"


# --------------------------------------------------------- C2: a figure that is too old


@pytest.mark.parametrize(
    ("now", "state"),
    [
        pytest.param("2026-06-23T10:00", "500.0", id="control_14_days"),
        pytest.param("2026-06-24T10:00", STATE_UNKNOWN, id="15_days"),
    ],
)
async def test_lead_116_a_figure_without_a_new_night_ends(
    house: House, hass_storage: dict[str, Any], now: str, state: str
) -> None:
    """The newest night is of 9 June. After 14 days it says nothing about today."""
    house.freezer.move_to(at(now))
    await restart_with(house, hass_storage, store=old_save(*(0.5,) * 7))
    assert house.state("sensor", "always_on") == state
    shown = house.attributes("sensor", "always_on")
    assert (shown["yearly_kwh"] is None) is (state == STATE_UNKNOWN)
    assert (shown["yearly_cost"] is None) is (state == STATE_UNKNOWN)


async def test_lead_116_one_new_night_does_not_bring_old_ones_back(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """After a gap of over 14 days the figure needs three new nights again."""
    house.freezer.move_to(at("2026-06-24T04:59"))
    store = old_save(*(0.5,) * 7)
    store["insight"]["baseload"]["hours"] = [
        ["2026-06-24", hour, 0.5] for hour in (1, 2, 3)
    ]
    await restart_with(house, hass_storage, store=store)
    await house.minutes(3)
    assert sorted(kept(house)) == [date(2026, 6, 24)]
    assert house.state("sensor", "always_on") == STATE_UNKNOWN


# ------------------------------------------------------------------ C3: other hours


async def test_lead_117_a_new_choice_of_hours_starts_the_figure_again(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Nights learned from other hours are not mixed with the hours chosen now."""
    house.freezer.move_to(at("2026-06-10T10:00"))
    await restart_with(house, hass_storage, store=old_save(*(0.5,) * 7))
    entry, hass = house.entry, house.hass
    assert entry is not None

    # Control: a change of something else, and a restart, keep the nights.
    options = {**entry.options, "export_limit": 5}
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done(wait_background_tasks=True)
    await reload(house)
    assert house.state("sensor", "always_on") == "500.0"

    options = {**options, "always_on_from": 9, "always_on_until": 13}
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert kept(house) == {}
    assert house.state("sensor", "always_on") == STATE_UNKNOWN

    # What is learned from the new hours stays over a restart.
    house.hub.insight.baseload.load({"nights": nights(EVE, 0.7, 0.7, 0.7)})
    await reload(house)
    assert house.state("sensor", "always_on") == "700.0"
