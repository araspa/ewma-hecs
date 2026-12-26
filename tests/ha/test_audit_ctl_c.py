# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A raised limit from before trackers, settings that do nothing, and hidden faults."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.const import DOMAIN

from . import test_car_limit as car_limit
from .common import FLAT, House, part
from .test_audit_ctl_b import change, settle
from .test_car_limit import LIMIT, LimitCharger
from .test_car_timer import TIMER
from .test_cars import CAR, LEVEL, TRACKER, begin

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


# ----------------------------- inventory-07: a setting for a car HECS cannot steer


@pytest.mark.parametrize(
    ("data", "steered"),
    [
        pytest.param(CAR, True, id="switch"),
        pytest.param({**CAR, **TIMER}, True, id="timer"),
        pytest.param({"name": "Test car", "soc": LEVEL}, False, id="only_watched"),
    ],
)
async def test_inventory_07_only_a_steered_car_has_a_grid_limit(
    hass: HomeAssistant, house: House, data: dict[str, Any], steered: bool
) -> None:
    """A car HECS can only watch gets no setting for how far to fill it."""
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", data)])
    assert house.entry is not None
    found = er.async_get(hass).async_get_entity_id(
        "number", DOMAIN, f"{house.entry.entry_id}_car_grid_limit"
    )
    assert (found is not None) == steered
    # Messages about a car that is not full enough use the target, so it stays.
    assert house.state("number", "car_car_target")


# ------------------------------------- tests-10: a fault in HECS has to be findable


@pytest.mark.parametrize(
    ("step", "words"),
    [
        ("_curtail", "Stopping sales went wrong"),
        ("_negative_price", "Telling of a price below zero went wrong"),
    ],
)
async def test_tests_10_a_fault_is_logged_once_with_its_cause(
    house: House,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    step: str,
    words: str,
) -> None:
    """A fault in HECS itself is an error in the log, once, with where it happened."""
    await house.start({"plan": FLAT})

    def broken(*_args: Any) -> None:
        raise TypeError("a made-up fault")

    monkeypatch.setattr(type(house.hub.guard), step, broken)
    caplog.clear()
    await house.minutes(5)
    seen = [
        (r.levelno, r.exc_info[0] if r.exc_info else None)
        for r in caplog.records
        if r.getMessage() == words
    ]
    caplog.clear()  # expected here, so the check for a clean log must not see it
    assert seen == [(logging.ERROR, TypeError)]


async def test_tests_10_a_device_that_refuses_is_only_a_warning(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """A device that does not take a write is no fault in HECS."""
    await house.start({"plan": FLAT})
    caplog.clear()
    for _ in range(2):  # nothing here offers input_number.set_value
        await house.hub.guard._write("input_number.not_there", 0.0)
    seen = [
        (r.levelno, r.exc_info)
        for r in caplog.records
        if r.getMessage().startswith("Could not set the export limit")
    ]
    assert seen == [(logging.WARNING, None)]
