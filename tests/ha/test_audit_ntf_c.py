# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A phone that is gone, a place in a warning, and money nobody measured."""

from __future__ import annotations

import json

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import FRONIUS, House
from .test_push import PHONE, Mobile, chosen, notes, push_of, settle

GONE = "notify.mobile_app_old_phone"
TABLET = "notify.test_tablet"


def notify_calls(house: House) -> list[tuple[str, str]]:
    """Every notify call: the action, and the entity it names."""
    return [
        (name, data.get("entity_id", ""))
        for name, data in house.calls
        if name.startswith("notify.")
    ]


@pytest.mark.parametrize("there", [None, "unavailable"])
async def test_gapsetup_01_a_phone_that_is_gone_keeps_the_message(
    hass: HomeAssistant, house: House, there: str | None
) -> None:
    """A message no chosen phone can get stays in Home Assistant."""
    assert await async_setup_component(hass, "notify", {})
    if there:
        hass.states.async_set(GONE, there)
    await house.start(chosen(notify=[GONE]))
    assert push_of(house).say("safety", "x", "Title", "Urgent words.", critical=True)
    await settle(hass)
    assert notes(hass).get("hecs_x", {}).get("message") == "Urgent words."
    assert notify_calls(house) == [("notify.send_message", GONE)]


async def test_gapsetup_01_control_a_working_phone_gets_it_once(
    hass: HomeAssistant, house: House
) -> None:
    """One phone that is gone neither repeats nor doubles what the other one got."""
    assert await async_setup_component(hass, "notify", {})
    phone = Mobile(hass)
    await house.start(chosen(notify=[GONE, PHONE]))
    push_of(house).say("safety", "x", "Title", "Urgent words.", critical=True)
    await settle(hass)
    assert [c["message"] for c in phone.got] == ["Urgent words."]
    assert "hecs_x" not in notes(hass)
    assert notify_calls(house) == [
        ("notify.send_message", GONE),
        ("notify.mobile_app_test_phone", ""),
    ]


async def test_gapsetup_01_control_an_entity_never_used_counts_as_reached(
    hass: HomeAssistant, house: House
) -> None:
    """A notify entity that is there but has sent nothing yet is a working target."""
    assert await async_setup_component(hass, "notify", {})
    hass.states.async_set(TABLET, "unknown")
    await house.start(chosen(notify=[TABLET]))
    push_of(house).say("safety", "x", "Title", "Urgent words.", critical=True)
    await settle(hass)
    assert "hecs_x" not in notes(hass)
    assert notify_calls(house) == [("notify.send_message", TABLET)]


@pytest.mark.parametrize("control", [True, False])
async def test_gapsetup_02_diagnostics_hold_no_place_from_a_warning(
    hass: HomeAssistant, house: House, control: bool
) -> None:
    """The downloaded file never carries the words of a weather warning."""
    hass.states.async_set(
        "sensor.test_warning", "Severe Thunderstorm Warning for Wallaby Creek"
    )
    house.soc = 30.0
    await house.add_inverter()
    await house.start({**FRONIUS, "warning_entities": ["sensor.test_warning"]})
    if control:
        await house.control()
    await house.minutes(2)
    assert "Wallaby Creek" in house.hub.data.why  # the owner still reads it at home
    assert house.entry is not None
    found = await async_get_config_entry_diagnostics(hass, house.entry)
    assert "Wallaby" not in json.dumps(found, default=str)
    # What HECS did, and that a storm was why, stay readable.
    assert "storm reserve" in found["why"]
    assert found["why"].endswith(". Storm reserve: [warning]")
