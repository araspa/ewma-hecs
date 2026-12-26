# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A message nobody received does not hold back the next one about the same thing."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.alerts import Alerts

from .common import TOU, House, at, part
from .test_push import CAR, Mobile, chosen, phone, push_of, settle

__all__ = ["phone"]  # the fixture, borrowed

HOME = "device_tracker.test_car"
FAULT = "Charger still drawing power after stop requests"


@pytest.mark.parametrize(
    ("quiet", "comes_back", "at_once", "in_the_end"),
    [
        (True, True, 0, 1),  # nobody got the first one, so the second one is news
        (True, False, 0, 0),  # over before anybody was told: nothing to tell
        (False, True, 1, 1),  # it was delivered: not again within its 20 hours
    ],
    ids=["held_and_back", "held_and_over", "delivered_and_back"],
)
async def test_lead_332_a_car_fault_that_is_back_is_told_after_the_quiet_hours(
    hass: HomeAssistant,
    house: House,
    phone: Mobile,
    quiet: bool,
    comes_back: bool,
    at_once: int,
    in_the_end: int,
) -> None:
    """A fault that went and came back before anybody was told is told once."""
    car: dict[str, Any] = {
        CAR["plugged"]: "connected",
        CAR["soc"]: 40,
        CAR["power"]: 0,
        CAR["switch"]: "off",
        HOME: "home",
    }
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        for entity_id, value in car.items():
            unit = {"unit_of_measurement": "W"} if entity_id == CAR["power"] else {}
            hass.states.async_set(entity_id, str(value), unit, force_update=True)

    house.report = report  # type: ignore[method-assign]
    house.freezer.move_to(at("2026-06-10T20:44"))
    hours = {"quiet_start": "20:00", "quiet_end": "23:00"} if quiet else {}
    await house.start(
        chosen("cars", alerts=["car"], **hours),
        [part("car", "car", "Test", {**CAR, "tracker": HOME})],
    )
    held = house.hub.cars["car"]
    held.mode = "now"
    held.problem = FAULT  # Watch only commands nothing, so the fault is put there
    house.hub.replan()

    def faults() -> int:
        return sum(FAULT in call["message"] for call in phone.got)

    await house.tick(4, seconds=60)
    assert faults() == at_once

    car[CAR["plugged"]] = "disconnected"  # a drive of 40 minutes
    await house.tick(40, seconds=60)
    assert push_of(house).waiting == []
    if comes_back:
        car[CAR["plugged"]] = "connected"
        held.problem = FAULT
        await house.tick(4, seconds=60)
    assert faults() == at_once

    await house.jump(at("2026-06-10T23:01"))
    await house.tick(2, seconds=60)
    assert faults() == in_the_end


@pytest.mark.parametrize("again", [True, False], ids=["below_again", "stays_above"])
async def test_lead_332_a_price_below_zero_again_is_told_after_the_quiet_hours(
    house: House, phone: Mobile, again: bool
) -> None:
    """A price that is below zero when the quiet hours end is told then."""

    def below(start: str, end: str) -> dict[str, Any]:
        return {
            "name": f"Below zero {start}",
            "rate": -0.05,
            "start": start,
            "end": end,
            "days": "all",
            "months": [],
            "direction": "import",
        }

    windows = [below("10:00", "10:30")] + ([below("11:30", "13:00")] if again else [])
    house.freezer.move_to(at("2026-06-10T10:20"))
    await house.start(
        {
            "plan": {**TOU, "windows": windows},
            **chosen("money", quiet_start="10:00", quiet_end="12:00"),
        }
    )
    push = push_of(house)
    await house.tick(2, seconds=60)
    assert [note.key for note in push.waiting] == ["negative_price"]
    await house.jump(at("2026-06-10T10:31"))
    assert push.waiting == []
    await house.jump(at("2026-06-10T11:31"))
    await house.tick(2, seconds=60)
    assert phone.got == []
    await house.jump(at("2026-06-10T12:01"))
    told = [c["message"] for c in phone.got if "Buying power costs" in c["message"]]
    assert len(told) == int(again)


async def test_lead_332_a_request_to_plug_in_is_told_after_the_quiet_hours(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A plug put in and pulled out in the quiet hours does not use up the request."""
    hass.states.async_set("switch.test_charger", "off")
    hass.states.async_set(CAR["plugged"], "disconnected")
    hass.states.async_set(CAR["soc"], "60")
    hass.states.async_set(CAR["power"], "0", {"unit_of_measurement": "kW"})
    house.freezer.move_to(at("2026-06-10T10:30"))
    await house.start(
        chosen("cars", quiet_start="10:00", quiet_end="12:00"),
        [part("car", "car", "Test car", CAR)],
    )
    push = push_of(house)
    # The spare sun request, sent the way Alerts sends it.
    assert push.say("cars", "sun_car", "Home energy", "Plug it in.")
    hass.states.async_set(CAR["plugged"], "connected")
    await house.minutes(2)
    assert push.waiting == []
    hass.states.async_set(CAR["plugged"], "disconnected")
    await house.minutes(2)
    assert push.say("cars", "sun_car", "Home energy", "Plug it in.")
    assert not push.say("cars", "sun_car", "Home energy", "Twice.")
    await house.jump(at("2026-06-10T12:01"))
    await settle(hass)
    assert [c["message"] for c in phone.got] == ["Plug it in."]


def forecast(low_at: datetime | None) -> Any:
    """What the battery low message looks at."""
    slot = SimpleNamespace(action="self_use", start=at("2026-06-10T15:30"))
    return SimpleNamespace(
        runs_low_at=low_at,
        meters=SimpleNamespace(soc=30.0),
        plan=SimpleNamespace(slots=[slot]),
    )


async def test_lead_332_a_battery_that_runs_low_after_all_is_told(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A held warning that was dropped is told when the battery runs low after all.

    Once told, it stays through one good look: a forecast can flicker.
    """
    house.freezer.move_to(at("2026-06-10T15:30"))
    await house.start(chosen("battery", quiet_start="14:00", quiet_end="17:00"))
    alerts, push = Alerts(house.hub), push_of(house)
    low = at("2026-06-10T22:00")

    def look(when: str, low_at: datetime | None) -> None:
        now = at(f"2026-06-10T{when}")
        house.freezer.move_to(now)
        alerts._battery_low(now, forecast(low_at))

    look("15:30", low)
    assert [note.key for note in push.waiting] == ["battery_low"]
    look("15:40", None)
    look("16:11", None)  # good for more than half an hour
    assert push.waiting == []
    look("16:20", low)
    await house.jump(at("2026-06-10T17:01"))
    await settle(hass)
    assert [c["message"] for c in phone.got] == [
        "The battery is at 30% and should run low around 22:00 tonight."
    ]
    look("17:03", None)
    await settle(hass)
    assert phone.cleared == []
    look("17:34", None)  # good for more than half an hour again
    await settle(hass)
    assert phone.cleared == ["hecs_battery_low"]
    look("17:35", low)  # it was delivered: not again within its 20 hours
    await settle(hass)
    assert len(phone.got) == 1
