# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the owner can choose the hours that the always-on use is learned from.

The invented home runs things without a meter at night, so its owner picks other hours.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN

from .common import BASE, House, at
from .insight_helpers import nights, reload, restart_with
from .test_config_flow import EN, settings

DAY = date(2026, 6, 10)
EVE = date(2026, 6, 9)
STEP = 180  # seconds between two updates: the longest gap that still counts as measured
KEPT = {"baseload": {"nights": nights(EVE, 0.5, 0.6), "hours": []}}
WAS = {date(2026, 6, 8): 0.5, EVE: 0.6}  # the same two nights, as HECS holds them


def hours(start: float, end: float) -> dict[str, Any]:
    """The two answers of the owner."""
    return {"always_on_from": start, "always_on_until": end}


async def until(house: House, clock: str) -> None:
    """Live on until a time of the same day."""
    left = at(f"{DAY}T{clock}") - dt_util.now()
    await house.tick(round(left.total_seconds() / STEP), seconds=STEP)


async def begin(
    house: House,
    storage: dict[str, Any],
    clock: str,
    use: dict[int, float],
    options: dict[str, Any],
) -> None:
    """A home in Watch only with two nights kept. `use` is its kW by hour of the day."""
    house.load, house.battery, house.soc = 0.0, 0.0, 100.0
    house.extra = lambda: use.get(dt_util.now().hour, 2.0)
    house.freezer.move_to(at(f"{DAY}T{clock}"))
    chosen = range(options.get("always_on_from", 1), options.get("always_on_until", 5))
    store = {"insight": {**KEPT, "night_hours": list(chosen)}}  # the same hours
    await restart_with(house, storage, store=store, watch_only=True, **options)


@pytest.mark.parametrize(
    ("options", "clock", "use", "end", "night"),
    [
        # Second lowest, by hand: 0.7 0.8 0.9 1.2
        pytest.param(
            hours(9, 13),
            "08:57",
            {9: 1.2, 10: 0.8, 11: 0.7, 12: 0.9},
            "13:03",
            0.8,
            id="09_to_13",
        ),
        # The night is not over at 05:00. By hand: 0.5 0.6 0.7 0.9 0.9
        pytest.param(
            hours(3, 8),
            "02:57",
            {3: 0.9, 4: 0.9, 5: 0.5, 6: 0.6, 7: 0.7},
            "08:03",
            0.6,
            id="03_to_08",
        ),
        # The shortest choice needs every one of its hours. By hand: 0.7 0.8 0.9
        pytest.param(
            hours(9, 12),
            "08:57",
            {9: 0.9, 10: 0.7, 11: 0.8, 12: 0.8},
            "12:03",
            0.8,
            id="09_to_12",
        ),
        # Control: a home that never opened the setting learns from 01:00 to 05:00.
        pytest.param(
            {},
            "00:57",
            {1: 1.2, 2: 0.8, 3: 0.7, 4: 0.9},
            "05:03",
            0.8,
            id="control_never_opened",
        ),
    ],
)
async def test_lead_117_the_chosen_hours_set_the_night(
    house: House,
    hass_storage: dict[str, Any],
    options: dict[str, Any],
    clock: str,
    use: dict[int, float],
    end: str,
    night: float,
) -> None:
    """A night is the second lowest of the chosen hours, known once they are over."""
    await begin(house, hass_storage, clock, use, options)
    await until(house, end)
    found = house.hub.insight.baseload.nights
    assert found == pytest.approx({**WAS, DAY: night}, abs=0.01)
    # The nights already kept stay, so by hand the middle one of 0.5, 0.6 and the new.
    assert house.state("sensor", "always_on") == "600.0"
    assert house.written() == []


async def test_lead_117_control_other_hours_do_not_count_unless_chosen(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A home that never opened the setting learns nothing from a quiet morning."""
    await begin(house, hass_storage, "08:57", dict.fromkeys(range(24), 0.3), {})
    await until(house, "13:03")
    assert house.hub.insight.baseload.nights == WAS
    assert house.hub.insight.baseload.hours == {}


async def test_lead_117_a_new_choice_drops_what_was_learned(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Hours and nights gathered before the choice changed are not mixed with it."""
    await begin(house, hass_storage, "00:57", {1: 0.4, 2: 0.4}, {})
    await until(house, "03:03")
    entry = house.entry
    assert entry is not None
    base = house.hub.insight.baseload
    assert base.hours == {DAY: pytest.approx({1: 0.4, 2: 0.4}, abs=0.05)}

    # Controls: a restart keeps them, and so does a change of something else.
    await reload(house)
    assert sorted(house.hub.insight.baseload.hours[DAY]) == [1, 2]
    options = {**entry.options, "export_limit": 5}
    house.hass.config_entries.async_update_entry(entry, options=options)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert sorted(house.hub.insight.baseload.hours[DAY]) == [1, 2]

    # 02:00 is an hour of the new choice too, but it was gathered for the old one.
    options = {**options, **hours(2, 6)}
    house.hass.config_entries.async_update_entry(entry, options=options)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.insight.baseload is not base
    assert house.hub.insight.baseload.hours == {}
    assert house.hub.insight.baseload.nights == {}


# ---------------------------------------------------------------------- the form


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """HECS, already set up but not running."""
    made = MockConfigEntry(domain=DOMAIN, title="HECS", options=dict(BASE))
    made.add_to_hass(hass)
    return made


@pytest.mark.parametrize(
    "wrong",
    [hours(9, 11), hours(9, 9), hours(13, 9), hours(22, 2), hours(9.5, 13)],
    ids=["two_hours", "none", "backwards", "over_midnight", "half_hour"],
)
async def test_lead_117_the_form_refuses_hours_that_cannot_work(
    hass: HomeAssistant, place: str, entry: MockConfigEntry, wrong: dict[str, Any]
) -> None:
    """Fewer than three whole hours of one day are refused in words, and not saved."""
    walk = await (await settings(hass, entry)).choose("init", "house")
    offered = {key: walk.offered().get(key) for key in hours(1, 5)}
    assert offered == hours(1, 5)  # what a home has that never opened the page
    await walk.answer("house", **wrong)
    assert walk.errors == {"always_on_until": "always_on_hours"}
    assert EN["options"]["error"]["always_on_hours"] == (
        "Choose whole hours on one day, with the end at least three hours after "
        "the start."
    )
    assert entry.options == BASE
    # What was typed is still there, in a group that is open.
    assert {key: walk.offered()[key] for key in wrong} == wrong
    group = walk.result["data_schema"].schema["always_on"]
    assert group.options["collapsed"] is False

    await walk.answer("house", **hours(9, 13))
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {**BASE, **hours(9, 13)}


async def test_lead_117_the_usual_hours_are_not_saved(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """Saving the page as it is changes nothing, and going back forgets the choice."""
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer("house")
    assert entry.options == BASE

    chosen = {**BASE, **hours(0, 4)}
    hass.config_entries.async_update_entry(entry, options=chosen)
    walk = await (await settings(hass, entry)).choose("init", "house")
    offered = {key: walk.offered().get(key) for key in hours(0, 4)}
    assert offered == hours(0, 4)
    await walk.answer("house")
    assert entry.options == chosen
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer("house", **hours(1, 5))
    assert entry.options == BASE
