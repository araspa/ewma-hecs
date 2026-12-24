# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A combined held message, and the hours a bill could not measure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

import custom_components.hecs
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.push import Push

from .common import House, at
from .test_push import Mobile, chosen, notes, push_of, settle

NIGHT = chosen("safety", quiet_start="21:00", quiet_end="07:00")


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def overnight(house: House, *keys: str) -> Push:
    """Messages raised at 23:00, held, and sent after the quiet hours."""
    house.freezer.move_to(at("2026-06-10T23:00"))
    await house.start(NIGHT)
    push = push_of(house)
    for key in keys:
        assert push.say("safety", key, "Title", f"About {key}.")
    house.freezer.move_to(at("2026-06-11T07:01"))
    push.flush(at("2026-06-11T07:01"))
    await settle(house.hass)
    return push


@pytest.mark.parametrize("restart", [False, True])
async def test_lead_20_a_combined_message_goes_when_all_its_causes_are_over(
    hass: HomeAssistant, house: House, phone: Mobile, restart: bool
) -> None:
    """A message is taken off the phone once everything it says is over."""
    push = await overnight(house, "stale_meters", "health")
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_held"]
    if restart:
        saved = json.loads(json.dumps(push.dump()))
        push = Push(house.hub)
        push.load(saved)
    push.clear("stale_meters")
    await settle(hass)
    assert phone.cleared == []  # the other line is still true
    push.clear("health")
    await settle(hass)
    assert phone.cleared == ["hecs_held"]
    push.clear("health")  # asked at every tick: taken away only once
    await settle(hass)
    assert phone.cleared == ["hecs_held"]


async def test_lead_20_without_a_phone_the_combined_notification_is_dismissed(
    hass: HomeAssistant, house: House
) -> None:
    """The same holds for the notification in Home Assistant."""
    house.freezer.move_to(at("2026-06-10T23:00"))
    await house.start({**NIGHT, "notify": []})
    push = push_of(house)
    push.say("safety", "stale_meters", "Title", "Meters.")
    push.say("safety", "health", "Title", "Health.")
    push.flush(at("2026-06-11T07:01"))
    assert "hecs_held" in notes(hass)
    push.clear("stale_meters")
    push.clear("health")
    assert "hecs_held" not in notes(hass)


async def test_lead_20_control_one_held_message_goes_when_its_cause_is_over(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A single held message keeps its own tag and is taken away as before."""
    push = await overnight(house, "stale_meters")
    push.clear("stale_meters")
    await settle(hass)
    assert phone.cleared == ["hecs_stale_meters"]


async def test_money_16_the_cost_sensors_say_how_many_hours_are_missing(
    house: House,
) -> None:
    """A cost with hours that nobody measured says how many there were."""
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start()
    for when in ("2026-06-08T10:00", "2026-06-10T08:00", "2026-06-10T11:00"):
        ts = int(at(when).timestamp())
        house.hub.ledger.rows[ts] = HourRow(ts=ts, seconds=3600)
    await house.minutes(6)
    # Today 08:00 to 12:00 is 4 hours, of which 08:00 and 11:00 were measured.
    assert house.attributes("sensor", "cost_today")["hours_missing"] == 2.0
    # The month runs from 8 June 10:00: 50 hours, of which 3 were measured.
    assert house.attributes("sensor", "cost_month")["hours_missing"] == 47.0
    folder = Path(custom_components.hecs.__file__).parent
    words = json.loads((folder / "translations" / "en.json").read_text("utf-8"))
    for key in ("cost_today", "cost_month"):
        named = words["entity"]["sensor"][key]["state_attributes"]["hours_missing"]
        assert named["name"] == "Hours without readings"
