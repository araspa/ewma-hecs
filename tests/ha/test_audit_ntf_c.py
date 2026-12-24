# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A phone that is gone, a place in a warning, and money nobody measured."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import House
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
