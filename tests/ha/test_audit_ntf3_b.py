# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A silent plug, a phone that is gone, a message that is over, and half hours."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.alerts import Alerts

from .common import House, at, part
from .test_push import PHONE, Mobile, chosen, notes, settle

PLUG = "sensor.test_washer"
WATTS = {"unit_of_measurement": "W"}
GONE = "notify.mobile_app_old_phone"

# ------------------------------------------- lead-51: a plug that falls silent


async def washing(house: House) -> None:
    """A washer that has been drawing 800 W for two minutes."""
    house.hass.states.async_set(PLUG, "1", WATTS)
    await house.start(parts=[part("appliance", "wash", "Test washer", {"power": PLUG})])
    for _ in range(4):
        house.hass.states.async_set(PLUG, "800", WATTS, force_update=True)
        await house.tick()
    assert house.state("binary_sensor", "wash_running") == "on"


@pytest.mark.parametrize(("lost", "minutes"), [("unavailable", 2), (None, 17)])
async def test_lead_51_a_silent_plug_leaves_running_unknown(
    house: House, lost: str | None, minutes: int
) -> None:
    """With no reading from the plug, whether the appliance runs is not known."""
    await washing(house)
    if lost:
        house.hass.states.async_set(PLUG, lost)
    await house.minutes(minutes)  # with None, the last report grows old
    assert house.state("binary_sensor", "wash_running") == "unknown"


async def test_lead_51_control_a_quiet_plug_still_says_off(house: House) -> None:
    """A plug at rest may stay silent: the appliance is known not to run."""
    await washing(house)
    house.hass.states.async_set(PLUG, "1", WATTS)
    await house.minutes(20)
    assert house.state("binary_sensor", "wash_running") == "off"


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


# ------------------------------------------ lead-66: high use that is over


async def big_use(house: House) -> Mobile:
    """An evening: 4.8 kW on a battery at 45 percent, and the message about it."""
    phone = Mobile(house.hass)
    house.freezer.move_to(at("2026-06-10T19:00"))
    house.soc, house.load = 45, 4.8
    await house.start(chosen("battery", alerts=["high_load"]))
    await house.minutes(7)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_high_load"]
    return phone


@pytest.mark.parametrize(("soc", "load"), [(45.0, 1.0), (52.0, 4.8)])
async def test_lead_66_a_high_use_message_is_taken_away_when_it_is_over(
    house: House, soc: float, load: float
) -> None:
    """A delivered warning goes once its cause has been over for five minutes."""
    phone = await big_use(house)
    house.battery = 0.0  # the level now stays where it is put
    house.soc, house.load = soc, load
    await house.minutes(7)
    assert phone.cleared == ["hecs_high_load"]
    house.soc, house.load = 45, 4.8  # back again: not said twice in four hours
    await house.minutes(8)
    assert len(phone.got) == 1


async def test_lead_66_control_a_short_pause_keeps_the_message(house: House) -> None:
    """An oven that switches off for two minutes is not over."""
    phone = await big_use(house)
    house.load = 1.0
    await house.minutes(2)
    house.load = 4.8
    await house.minutes(7)
    assert phone.cleared == []
