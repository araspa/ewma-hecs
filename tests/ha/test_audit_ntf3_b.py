# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A silent plug, a phone that is gone, a message that is over, and half hours."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.alerts import Alerts

from .common import House
from .test_push import PHONE, Mobile, chosen, notes, settle

PLUG = "sensor.test_washer"
WATTS = {"unit_of_measurement": "W"}
GONE = "notify.mobile_app_old_phone"

# ----------------------------------------- lead-56: a test alert nobody can get


async def press_test(house: House) -> None:
    """Press Send a test alert."""
    await house.call("button.press", house.entity("button", "send_test_alert"))
    await settle(house.hass)


@pytest.mark.parametrize("there", [None, "unavailable"])
async def test_lead_56_a_test_alert_names_a_phone_it_cannot_reach(
    hass: HomeAssistant, house: House, there: str | None
) -> None:
    """A test of the alerts says on screen when a chosen phone did not get it."""
    assert await async_setup_component(hass, "notify", {})
    if there:
        hass.states.async_set(GONE, there)
    await house.start(chosen(notify=[GONE]))
    await press_test(house)
    assert GONE in notes(hass).get("hecs_test", {}).get("message", "")


async def test_lead_56_one_gone_phone_of_two_is_named_until_it_works(
    hass: HomeAssistant, house: House
) -> None:
    """A phone that works does not hide one that is gone, and a good test clears it."""
    assert await async_setup_component(hass, "notify", {})
    phone = Mobile(hass)
    await house.start(chosen(notify=[GONE, PHONE]))
    await press_test(house)
    assert len(phone.got) == 1
    said = notes(hass).get("hecs_test", {}).get("message", "")
    assert GONE in said
    assert PHONE not in said
    hass.services.async_register("notify", "mobile_app_old_phone", phone.hear)
    await press_test(house)
    assert "hecs_test" not in notes(hass)


async def test_lead_56_control_a_working_phone_leaves_no_note(
    hass: HomeAssistant, house: House
) -> None:
    """When the test arrives there is nothing to add on screen."""
    phone = Mobile(hass)
    await house.start(chosen(notify=[PHONE]))
    await press_test(house)
    assert [c["message"] for c in phone.got] == [
        "This is a test from HECS. Alerts reach this phone."
    ]
    assert "hecs_test" not in notes(hass)
