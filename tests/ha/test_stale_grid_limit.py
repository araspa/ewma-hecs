# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A grid limit left over from a car HECS can only watch is taken away."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.const import DOMAIN

from .common import FLAT, House, part
from .test_cars import CAR, POWER, Charger

WATCHED: dict[str, Any] = {"name": "Test car", "power": POWER, "car_kwh": 60}


async def reload(house: House, data: dict[str, Any] | None = None) -> None:
    hass, entry = house.hass, house.entry
    assert entry
    if data is None:
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        sub = entry.subentries["car"]
        hass.config_entries.async_update_subentry(entry, sub, data=data)
    await hass.async_block_till_done(wait_background_tasks=True)


def leftover(house: House, key: str = "car_grid_limit") -> str:
    """What an older version made and left behind."""
    assert house.entry
    return (
        er.async_get(house.hass)
        .async_get_or_create(
            "number",
            DOMAIN,
            f"{house.entry.entry_id}_{key}",
            config_entry=house.entry,
        )
        .entity_id
    )


def known(hass: HomeAssistant, entity_id: str) -> bool:
    return er.async_get(hass).async_get(entity_id) is not None


async def test_the_old_entry_of_a_watched_car_goes(
    hass: HomeAssistant, house: House
) -> None:
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", WATCHED)])
    old = leftover(house)
    other = leftover(house, "gone_grid_limit")  # not a car of this house
    await reload(house)
    assert not known(hass, old)
    assert known(hass, other)
    assert known(hass, house.entity("number", "car_car_target"))


@pytest.mark.parametrize(
    "data",
    [
        CAR,
        {**WATCHED, "timer_start": "time.test_start", "timer_end": "time.test_end"},
    ],
    ids=["charger", "timer"],
)
async def test_a_grid_limit_that_can_be_used_stays(
    hass: HomeAssistant, house: House, data: dict[str, Any]
) -> None:
    await Charger(house).add()
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", data)])
    entity = house.entity("number", "car_grid_limit")
    er.async_get(hass).async_update_entity(entity, name="My own name")
    await reload(house)
    entry = er.async_get(hass).async_get(entity)
    assert entry
    assert entry.name == "My own name"


async def test_it_comes_back_with_control(hass: HomeAssistant, house: House) -> None:
    await Charger(house).add()
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", WATCHED)])
    old = leftover(house)
    await reload(house)
    assert not known(hass, old)
    await reload(house, CAR)
    assert known(hass, house.entity("number", "car_grid_limit"))
