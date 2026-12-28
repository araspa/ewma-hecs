# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the plug of a load really gets when it refuses to stop, minute by minute."""

from __future__ import annotations

from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .common import House
from .insight_helpers import notes
from .test_deleted_and_rewired_devices import sunny_pump
from .test_loads import PUMP
from .test_saved_state_after_restart import enable
from .test_state_across_stop_and_error import OFF, ON, wrap

STARTED = (ON, {"entity_id": PUMP})
STOPPED = (OFF, {"entity_id": PUMP})


async def running(house: House) -> None:
    """HECS runs the pump on spare sun, and has done so for its shortest run."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(20)
    assert house.sent() == [STARTED]
    assert house.hass.states.is_state(PUMP, "on")
    house.calls.clear()


def refusing(house: House, times: int) -> list[int]:
    """The plug refuses this many stops. Returns the seconds from the first to each."""
    first = 0.0
    after: list[int] = []

    async def refuse(_call: ServiceCall) -> None:
        nonlocal first
        now = dt_util.utcnow().timestamp()
        first = first or now
        after.append(round(now - first))
        if len(after) <= times:
            raise HomeAssistantError("not now")

    wrap(house, OFF, refuse)
    return after


async def test_the_pump_rests_after_the_owners_stop(house: House) -> None:
    """HECS was disabled and enabled in between, and the rest is still ten minutes."""
    await running(house)
    await enable(house, False)
    assert house.sent() == [STOPPED]
    house.freezer.tick(600)
    await house.call(ON, PUMP)  # by the owner
    house.freezer.tick(600)
    house.report()
    await enable(house, True)
    await house.minutes(5)
    await house.call(OFF, PUMP)  # by the owner
    house.calls.clear()
    # Seen off at the next step. Ten minutes of rest from there end at 10.5 minutes.
    await house.minutes(10)
    assert house.sent() == []
    await house.minutes(1)
    assert house.sent() == [STARTED]


async def test_a_plug_that_refuses_once_is_off_a_minute_later(
    house: House,
) -> None:
    """The sun is gone and the first stop fails. The pump does not run on for long."""
    await running(house)
    after = refusing(house, 1)
    house.pv = 0.0
    await house.minutes(12)
    assert after == [0, 60]
    assert house.sent() == [STOPPED, STOPPED]
    assert house.hass.states.is_state(PUMP, "off")


async def test_a_plug_that_never_answers_is_asked_less_often(
    house: House,
) -> None:
    """Control goes off. Five orders in five minutes, and then one every ten."""
    await running(house)
    after = refusing(house, 1000)
    await house.control(on=False)
    await house.minutes(30)
    assert after == [0, 60, 120, 180, 240, 840, 1440]
    assert house.sent() == [STOPPED] * 7
    # HECS is disabled while it waits: the last order is given all the same, and the
    # owner is told that the pump is still on.
    house.calls.clear()
    await enable(house, False)
    assert house.sent() == [STOPPED]
    assert house.hass.states.is_state(PUMP, "on")
    assert "Test pump" in notes(house.hass)["hecs_still_on"]
