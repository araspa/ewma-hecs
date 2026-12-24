# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A raised limit from before trackers, settings that do nothing, and hidden faults."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import DOMAIN

from . import test_car_limit as car_limit
from .common import House
from .test_audit_ctl_b import change, settle
from .test_car_limit import LIMIT, LimitCharger
from .test_cars import TRACKER, begin

# --------------------------------- release-01: a limit raised before trackers


@pytest.mark.parametrize(
    ("tracked", "by_hand", "expected"),
    [
        pytest.param(True, False, [95.0, 80.0], id="tracker_all_along"),
        pytest.param(False, False, [95.0, 80.0], id="tracker_added_later"),
        pytest.param(False, True, [95.0, 60.0], id="changed_by_hand"),
    ],
)
async def test_release_01_a_limit_raised_before_trackers_is_put_back(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    tracked: bool,
    by_hand: bool,
    expected: list[float],
) -> None:
    """The owner's limit stays owed when the car had no tracker at the update."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await car_limit.target(house, 92)
    await house.minutes(2)
    assert car_limit.writes(house) == [95.0]  # 92, up to the limit's own step of 5
    hass.states.async_set(TRACKER, "not_home")
    entry = house.entry
    assert entry is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    if not tracked:
        # What an older release left behind: a raised limit, and no tracker anywhere.
        kept = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["cars"]["car"]
        assert kept["limit"]["saved"] == 80
        del kept["tracker"]
        sub = entry.subentries["car"]
        data = {k: v for k, v in sub.data.items() if k != "tracker"}
        hass.config_entries.async_update_subentry(entry, sub, data=data)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    await house.minutes(5)
    assert car_limit.writes(house) == [95.0]  # not known to be home, so nothing yet
    if by_hand:
        await house.call("input_number.set_value", LIMIT, value=60)
        await house.minutes(5)
    if not tracked:
        await change(house, "car", tracker=TRACKER)
    charger.plugged = False
    hass.states.async_set(TRACKER, "home")
    await house.minutes(5)
    assert car_limit.writes(house) == expected
    assert car_limit.limit(house) == expected[-1]
