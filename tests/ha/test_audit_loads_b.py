# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a stop by hand during a run that somebody asked for."""

from __future__ import annotations

import pytest

from .common import House, at
from .test_loads import PUMP, add_pump, device, pump

ON = ("input_boolean.turn_on", {"entity_id": PUMP})


@pytest.mark.parametrize("started_by_hand", [True, False])
async def test_ev_06_a_pump_stopped_by_hand_during_run_now_stays_off(
    house: House, started_by_hand: bool
) -> None:
    """A pump that a person stops during 'Run now' stays off for the day."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 0.0
    await house.start(parts=[pump()])
    await house.control()
    if started_by_hand:
        await house.call("input_boolean.turn_on", PUMP)
        await house.minutes(5)
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=120)
    await house.minutes(5)
    assert house.sent() == [ON]  # by the person, or by HECS because of Run now
    assert house.state("sensor", "pump_load_status") == "Running because you asked"
    await house.call("input_boolean.turn_off", PUMP)
    house.calls.clear()
    await house.minutes(30)
    assert house.sent() == []
    assert (
        house.state("sensor", "pump_load_status")
        == "Switched off by hand, so leaving it off today"
    )
