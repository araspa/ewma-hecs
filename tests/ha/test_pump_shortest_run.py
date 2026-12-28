# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The shortest run of a pump that refuses to stop, in the plan."""

from __future__ import annotations

import pytest

from .common import House, at
from .test_load_plug_minute_by_minute import refusing
from .test_loads import PUMP, add_pump, pump, set_mode


@pytest.mark.parametrize("refuses", [False, True], ids=["control", "refuses"])
async def test_a_failed_stop_does_not_start_the_shortest_run_again(
    house: House, refuses: bool
) -> None:
    """What is left of the shortest run counts from the start of the run.

    30 minutes a day are wanted. The pump runs from 10:02:30 to 10:27, so about 5 are
    left. Its shortest run of 15 minutes is long over, so those 5 can be booked.
    """
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 5.0
    await house.start(parts=[pump(daily_minutes=30)])
    await house.control()
    await house.minutes(27)
    assert house.hass.states.is_state(PUMP, "on")
    if refuses:
        refusing(house, 1000)
        await house.control(on=False)
    await set_mode(house, "smart")
    await house.minutes(1)
    assert house.hass.states.is_state(PUMP, "on")
    assert house.hub.loads["pump"].control.ours
    booking = house.hub.bookings["pump"]
    assert booking.short == pytest.approx(0, abs=1e-6)
    assert sum(booking.slots.values()) == pytest.approx(5 / 60, abs=0.03)
