# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit after another setting is picked, price news, and Watch only texts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.hecs.const import PUSH_NEGATIVE_PRICE

from .common import House, at
from .test_curtail import FEED, LIMIT, LIVE, PRICE, WATTS, prices, sunny
from .test_push import Mobile, chosen
from .test_push_wiring import told
from .test_trial import press, ready

OTHER = "input_number.test_other_limit"
RENAMED = "input_number.test_new_name"
TEXTS = Path(__file__).parents[2] / "custom_components/hecs/translations/en.json"


# ------------------------------------------------------ another export limit


async def two_limits(hass: HomeAssistant, house: House, other: int) -> None:
    """HECS holds the first of two export limits at zero. The other one is free."""
    limit = {"min": 0, "max": 10000}
    assert await async_setup_component(
        hass,
        "input_number",
        {
            "input_number": {
                "test_export_limit": {**limit, "initial": 5000},
                "test_other_limit": {**limit, "initial": other},
                "test_charge_power": WATTS,
                "test_discharge_power": WATTS,
            }
        },
    )
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert writes(house) == [(LIMIT, 0.0)]


def writes(house: House) -> list[tuple[str, float]]:
    """Every value written to any export limit, in order."""
    found = []
    for _, data in house.sent("input_number.set_value"):
        ids = data["entity_id"]
        one = ids if isinstance(ids, str) else ids[0]
        if one in (LIMIT, OTHER, RENAMED):
            found.append((one, float(data["value"])))
    return found


async def pick(house: House, limit: str | None) -> None:
    """The owner picks another export limit setting, or none."""
    entry = house.entry
    assert entry is not None
    options = {k: v for k, v in entry.options.items() if k != "export_control"}
    if limit:
        options["export_control"] = limit
    manager = house.hass.config_entries
    manager.async_update_entry(entry, options=options)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def test_lead_33_the_old_value_is_not_written_to_another_setting(
    hass: HomeAssistant, house: House
) -> None:
    """After another export limit is picked, that one keeps the owner's own zero."""
    await two_limits(hass, house, other=0)
    await pick(house, OTHER)
    await house.minutes(5)
    # HECS took 5000 from the first setting only, so only that one gets it back.
    # The owner has the other one at 0, and HECS never wrote there.
    assert writes(house) == [(LIMIT, 0.0), (LIMIT, 5000.0)]


@pytest.mark.parametrize("limit", [OTHER, None])
async def test_lead_33_a_failed_put_back_goes_to_the_old_setting(
    hass: HomeAssistant, house: House, limit: str | None
) -> None:
    """The limit HECS set to zero is put back, whatever setting is picked now."""
    await two_limits(hass, house, other=8000)

    async def refused(_entity_id: str, _value: float) -> None:
        return None

    house.hub.guard._write = refused  # type: ignore[method-assign]
    prices(house, "0.05")
    await pick(house, limit)
    await house.minutes(3)
    # The write failed while HECS stopped, so the first setting was still at 0.
    assert writes(house) == [(LIMIT, 0.0), (LIMIT, 5000.0)]
    assert house.hub.guard.curtail.pending is None


async def test_lead_33_the_new_setting_is_used_once_the_old_one_is_back(
    hass: HomeAssistant, house: House
) -> None:
    """HECS steers the setting that is picked now, after it gave the old one back."""
    await two_limits(hass, house, other=8000)
    await pick(house, OTHER)
    await house.minutes(4)
    assert writes(house)[:3] == [(LIMIT, 0.0), (LIMIT, 5000.0), (OTHER, 0.0)]


async def test_lead_33_a_renamed_setting_still_gets_its_value(
    hass: HomeAssistant, house: House
) -> None:
    """When the old name is gone, the value owed goes to the setting picked now."""
    await two_limits(hass, house, other=0)
    er.async_get(hass).async_update_entity(LIMIT, new_entity_id=RENAMED)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(LIMIT) is None
    prices(house, "0.05")
    # While Home Assistant starts, the old one may only be late, so HECS waits.
    hass.set_state(CoreState.starting)
    await pick(house, RENAMED)
    await house.minutes(2)
    assert [w for w in writes(house) if w[0] == RENAMED] == []
    hass.set_state(CoreState.running)
    await house.minutes(2)
    # The new name shows the zero that HECS wrote, so 5000 is owed there.
    assert [w for w in writes(house) if w[0] == RENAMED] == [(RENAMED, 5000.0)]
