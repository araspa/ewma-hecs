# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a person's stop during 'Run now', and a washer that a restart cuts in two."""

from __future__ import annotations

import pytest

from .common import House, at, part
from .test_audit_loads_a import _nothing, _restart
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


@pytest.mark.parametrize("pausing", [True, False])
async def test_lead_12_a_washer_run_cut_by_a_restart_does_not_teach(
    house: House, pausing: bool
) -> None:
    """The usual energy of a run does not change when HECS restarts half way one."""
    plug = "sensor.test_washer"

    async def washer(watts: int, minutes: int) -> None:
        for _ in range(minutes * 2):
            house.hass.states.async_set(
                plug, str(watts), {"unit_of_measurement": "W"}, force_update=True
            )
            await house.tick()

    house.hass.states.async_set(plug, "1", {"unit_of_measurement": "W"})
    await house.start(parts=[part("appliance", "wash", "Test washer", {"power": plug})])
    await washer(1, 6)
    await washer(1000, 60)  # a whole run: 1 kWh
    await washer(1, 8)
    usual = float(house.state("sensor", "wash_usual_run_energy"))
    assert usual == pytest.approx(1.0, abs=0.05)
    await washer(1000, 30)
    if pausing:
        await washer(1, 1)
    await _restart(house, _nothing)
    if pausing:
        await washer(1, 1)
    await washer(1000, 30)  # the other half: 0.5 kWh
    await washer(1, 8)
    assert float(house.state("sensor", "wash_last_run_energy")) == pytest.approx(
        0.5, abs=0.05
    )
    assert float(house.state("sensor", "wash_usual_run_energy")) == pytest.approx(
        usual, abs=0.01
    )
