# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a load that drops out of sight, for a while or for good.

The invented home uses 0.85 kW at rest. HECS only watches, so it must send nothing.
"""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .common import House, at, part
from .test_audit_base_a import (
    DAY,
    WATER,
    WATER_SWITCH,
    begin,
    minute,
    night,
    until,
    water,
)

PLUG = "switch.test_dehumidifier"


def dryer(kw: float) -> Any:
    """A load on a smart plug that HECS may switch, without a power meter."""
    data = {"name": "Dehumidifier", "kind": "other", "kw": kw, "entity": PLUG}
    return part("load", "dry", "Dehumidifier", data)


async def restart_ha(house: House, entity_id: str) -> None:
    """Home Assistant starts again, so its switch gets a new time of change."""
    assert house.entry is not None
    entries = house.hass.config_entries
    assert await entries.async_unload(house.entry.entry_id)
    house.hass.states.async_remove(entity_id)
    house.report()
    assert await entries.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


def hours_of(house: House, day: str) -> dict[int, float]:
    """The hours of an open night that count for the figure, in kW."""
    found = house.hub.insight.baseload.hours.get(at(f"{day}T00:00").date(), {})
    return {hour: round(kw, 3) for hour, kw in found.items()}


async def next_night(house: House, day: str) -> dict[int, float]:
    """The hour from 01:00 of a later day."""
    await house.jump(at(f"{day}T00:58:30"))
    await until(house, "02:02")
    return hours_of(house, day)


# --------------------------------------------- lead-243: a plug that was put away


@pytest.mark.parametrize(
    "kw",
    [
        pytest.param(0.6, id="small_load"),  # half is 0.30 kW, under the 0.85 at rest
        pytest.param(3.5, id="control_large_load"),  # half is 1.75 kW, above it
    ],
)
async def test_lead_243_a_plug_that_was_put_away_does_not_hide_the_hour(
    hass: HomeAssistant, house: House, kw: float
) -> None:
    """A plug that has been gone for nine days says nothing about tonight."""
    house.freezer.move_to(at("2026-06-01T09:00"))
    hass.states.async_set(PLUG, "unavailable")
    await begin(house, [], [dryer(kw)], {PLUG: lambda: "unavailable"})
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_243_a_plug_that_was_off_when_it_went_away_cannot_run(
    house: House,
) -> None:
    """The last word of the plug was off, and a restart does not forget that."""
    await begin(
        house,
        [],
        [dryer(0.6)],
        {PLUG: lambda: "off" if minute() < 120 else "unavailable"},
    )
    await until(house, "02:20")
    await restart_ha(house, PLUG)
    await until(house, "04:02")
    assert night(house) == pytest.approx({2: 0.85, 3: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_243_a_plug_that_was_on_is_unknown_for_one_day(
    house: House,
) -> None:
    """A load that ran when it was lost may run on, but not for all time."""
    gone = at(f"{DAY}T02:05")
    await begin(
        house,
        [],
        [dryer(0.6)],
        {PLUG: lambda: "on" if dt_util.now() < gone else "unavailable"},
    )
    await until(house, "03:02")
    assert night(house) == {}  # control: 0.25 or 0.85 kW at rest, nobody can tell
    assert await next_night(house, "2026-06-11") == {}  # 23 hours later
    await restart_ha(house, PLUG)  # the day does not start again
    await until(house, "04:02")
    # By hand: the day is over at 02:05, so the hour from 03:00 is the first that counts.
    assert hours_of(house, "2026-06-11") == {3: 0.85}
    assert house.written() == []


# ------------------------------------- lead-257: the same load in the learned house use


async def test_lead_257_a_load_the_owner_started_is_not_house_use(
    house: House,
) -> None:
    """HECS did not start the heater, but it draws its 3.5 kW all the same."""
    gone, back = at(f"{DAY}T02:05"), at(f"{DAY}T02:50")
    load = part(
        "load", "water", "Hot water", {**WATER, "entity": WATER_SWITCH, "power": None}
    )
    await begin(
        house,
        [water()],
        [load],
        {WATER_SWITCH: lambda: "unavailable" if gone <= dt_util.now() < back else "on"},
    )
    hub = house.hub
    assert hub.data.base_kw == pytest.approx(0.85)  # control: seen, so it comes off
    await until(house, "02:20")
    assert hub.data.load_kw == pytest.approx(4.35)
    assert hub.data.base_kw is None  # 0.85 or 4.35 kW: nobody can tell
    await until(house, "04:02")
    start = int(at(f"{DAY}T02:00").timestamp())
    lost, good = hub.ledger.between(start, start + 7200)
    # By hand: 45 minutes of 3.5 kW put about 2.6 kWh in the first hour.
    assert lost.base_load > 3
    assert (hub.use_known(lost), hub.use_known(good)) == (False, True)
    assert house.written() == []


@pytest.mark.parametrize("ours", [False, True], ids=["by_hand", "by_hecs"])
async def test_lead_257_a_load_that_is_gone_for_good_does_not_end_learning(
    house: House, ours: bool
) -> None:
    """After a day out of sight the use of the house is learned again."""
    gone = at(f"{DAY}T02:05")
    await begin(
        house,
        [],
        [dryer(0.6)],
        {PLUG: lambda: "on" if dt_util.now() < gone else "unavailable"},
    )
    house.hub.loads["dry"].control.ours = ours
    await until(house, "02:20")
    assert house.hub.data.base_kw is None
    await house.jump(at("2026-06-11T02:00:00"))
    assert house.hub.data.base_kw is None
    await house.jump(at("2026-06-11T02:06:00"))
    assert house.hub.data.base_kw == pytest.approx(0.85)
