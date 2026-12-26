# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the owner is told when HECS goes and cannot switch off what it started."""

from __future__ import annotations

import pytest
from homeassistant.core import ServiceCall

from custom_components.hecs import STOPPED

from .common import House, at
from .insight_helpers import notes
from .test_audit_coord_life import (
    FIRST,
    OFF,
    ON,
    SECOND,
    disable,
    start_again,
    stop,
    two_loads,
    wrap,
)
from .test_audit_ctl_b import settle
from .test_cars import AMPS, PLUG, SWITCH, Charger, begin
from .test_loads import PUMP, device
from .test_safety_net import running_pump

# ------------------------------------------------------------------- lead-89


def message(names: str) -> str:
    """The whole text the owner reads."""
    return (
        f"HECS stopped, but could not switch off {names}. Please check that it is off."
    )


def told(house: House) -> list[str]:
    """Every note about something that was left on."""
    return [text for text in notes(house.hass).values() if "switch off" in text]


async def leave(house: House, gone: str) -> None:
    """The owner disables or deletes HECS."""
    assert house.entry
    if gone == "disabled":
        await disable(house)
    else:
        await house.hass.config_entries.async_remove(house.entry.entry_id)
    await settle(house.hass)


def breakable(house: House) -> list[bool]:
    """A network that is down, so no plug can be switched off, until this is empty."""
    down = [True]

    async def lost(_call: ServiceCall) -> None:
        if down:
            raise ConnectionError("The plug is away")

    wrap(house, OFF, lost)
    return down


@pytest.mark.parametrize("gone", ["disabled", "deleted"])
@pytest.mark.parametrize(
    ("plug", "left"),
    [("answers", "off"), ("refuses", "on"), ("unavailable", "unavailable")],
)
async def test_lead_89_a_load_left_on_when_hecs_goes_is_told(
    house: House, gone: str, plug: str, left: str
) -> None:
    """HECS that goes names the load it could not stop, and is silent when it did."""
    await running_pump(house)
    if plug == "refuses":
        breakable(house)
    elif plug == "unavailable":
        house.hass.states.async_set(PUMP, "unavailable")
    house.calls.clear()
    await leave(house, gone)
    assert house.hass.states.is_state(PUMP, left)
    # A plug that is not there is not asked, one that is there is asked once.
    asked = [] if plug == "unavailable" else [(OFF, {"entity_id": PUMP})]
    assert house.sent() == asked
    assert told(house) == ([] if plug == "answers" else [message("Test pump")])


async def test_lead_89_a_load_of_the_owner_is_not_named(house: House) -> None:
    """Two plugs drop out. Only the one that HECS switched on is its to answer for."""
    await house.start(parts=await two_loads(house))
    await house.control()
    await house.call(ON, SECOND)
    await house.call("hecs.run_load", device_id=device(house, "first"), minutes=300)
    await house.tick(2)
    for entity in (FIRST, SECOND):
        assert house.hass.states.is_state(entity, "on")
        house.hass.states.async_set(entity, "unavailable")
    house.calls.clear()
    await leave(house, "disabled")
    assert house.sent() == []
    assert told(house) == [message("Test first")]


async def charging_car(house: House) -> Charger:
    """A car that HECS charges because somebody asked. The home battery is full."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    await begin(house, "2026-06-10T11:00", "now")
    await house.minutes(3)
    assert charger.on
    house.calls.clear()
    return charger


async def test_lead_89_the_note_about_a_car_goes_once_it_was_stopped(
    house: House,
) -> None:
    """The charger is away when HECS is disabled, and back when HECS is deleted."""
    charger = await charging_car(house)
    down = breakable(house)
    await leave(house, "disabled")
    assert charger.on
    assert told(house) == [message("Test car")]
    down.clear()
    house.freezer.tick(600)
    house.report()
    await leave(house, "deleted")
    assert house.sent() == [(OFF, {"entity_id": SWITCH})] * 2
    assert not charger.on
    assert told(house) == []


async def test_lead_89_a_car_that_stopped_is_not_named(house: House) -> None:
    """A charger that took the order gives no note, disabled or deleted."""
    charger = await charging_car(house)
    await leave(house, "disabled")
    assert not charger.on
    assert told(house) == []
    house.freezer.tick(600)
    house.report()
    await leave(house, "deleted")
    # One stop, and later the owner's own 32 A back, as the car is seen to be idle.
    assert house.sent() == [
        (OFF, {"entity_id": SWITCH}),
        ("input_number.set_value", {"entity_id": AMPS, "value": 32.0}),
    ]
    assert told(house) == []


async def test_lead_89_a_car_charged_by_hand_is_not_named(house: House) -> None:
    """HECS never stops a charge of the owner, so it has nothing to tell about it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    await begin(house, "2026-06-10T11:00", "off")
    await house.call(ON, SWITCH)
    await house.minutes(3)
    house.calls.clear()
    await leave(house, "disabled")
    assert charger.on
    assert house.sent() == []
    assert told(house) == []


async def test_lead_89_a_charge_not_seen_since_a_restart_is_told(house: House) -> None:
    """After a restart the plug sensor is not back yet, so HECS cannot stop its car."""
    charger = await charging_car(house)
    await stop(house)
    house.hass.data.pop(STOPPED)  # Home Assistant itself was restarted
    usual = house.report

    def late(seconds: float = 0.0) -> None:
        usual(seconds)
        house.hass.states.async_set(PLUG, "unavailable")

    house.report = late  # type: ignore[method-assign]
    await start_again(house, at("2026-06-10T11:05").isoformat())
    house.calls.clear()
    await leave(house, "disabled")
    assert charger.on
    assert house.sent() == []
    assert told(house) == [message("Test car")]
