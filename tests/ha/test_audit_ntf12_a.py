# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Car messages leave the phone once their cause is known to be over."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import House, at, part
from .test_push import CAR, Mobile, chosen, phone

__all__ = ["phone"]  # the fixture, borrowed

HOME = "device_tracker.test_car"
# What each message needs: the car's mode and level when it is sent.
SENT_IN = {"stuck": ("now", 40), "short": ("smart", 20), "dead_end": ("solar", 40)}


@pytest.mark.parametrize(
    ("kind", "then", "gone"),
    [
        ("stuck", "unplugged", True),
        ("stuck", "charging", True),
        ("stuck", "plug_unknown", False),
        ("stuck", "still_stuck", False),
        ("short", "full", True),
        ("short", "other_mode", True),
        ("short", "level_unknown", False),
        ("short", "unplugged", False),  # it is no less short for that
        ("dead_end", "unplugged", True),
        ("dead_end", "other_mode", True),
        ("dead_end", "enough", True),
        ("dead_end", "plug_unknown", False),
        ("dead_end", "level_unknown", False),
    ],
)
async def test_lead_310_a_car_message_goes_when_its_cause_is_known_to_be_over(
    hass: HomeAssistant,
    house: House,
    phone: Mobile,
    kind: str,
    then: str,
    gone: bool,
) -> None:
    """A car message is taken away when its cause is over, and kept on a guess."""
    mode, level = SENT_IN[kind]
    car: dict[str, Any] = {
        CAR["plugged"]: "connected",
        CAR["soc"]: level,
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
    parked = {**CAR, "tracker": HOME}
    house.freezer.move_to(at("2026-06-10T20:44"))
    await house.start(
        chosen("cars", alerts=["car"]), [part("car", "car", "Test", parked)]
    )
    held = house.hub.cars["car"]
    held.mode = mode
    if kind == "stuck":  # Watch only commands nothing, so the fault is put there
        held.problem = "Charger still drawing power after stop requests"
    house.hub.replan()
    await house.tick(4, seconds=60)
    tag = f"hecs_{kind}_car"
    assert tag in [c["data"]["tag"] for c in phone.got]
    assert tag not in phone.cleared

    if then == "unplugged":
        car[CAR["plugged"]] = "disconnected"
    elif then == "plug_unknown":
        car[CAR["plugged"]] = "unavailable"
    elif then == "level_unknown":
        car[CAR["soc"]] = "unavailable"
        car[CAR["plugged"]] = "unavailable"
    elif then == "charging":
        await house.control()  # only then does HECS ask a car to charge
        held.problem = None
        car[CAR["power"]], car[CAR["switch"]] = 2300, "on"
    elif then in ("full", "enough"):
        car[CAR["soc"]] = 85  # the target is 80
    elif then == "other_mode":
        held.mode = "now" if kind == "dead_end" else "cheap"
    # Not at once: a plug or a level that flickers takes nothing away.
    await house.tick(5, seconds=60)
    assert tag not in phone.cleared
    await house.tick(40, seconds=60)
    assert (tag in phone.cleared) is gone
    if then != "charging":  # there control is on, so HECS itself writes
        assert not house.written()  # a message commands nothing
