# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a load whose switch is back late."""

from __future__ import annotations

from typing import Any

import pytest

from .common import House, at
from .test_audit_coord_life import OFF, ON, crash, start_again
from .test_loads import PUMP, add_pump, device, pump


@pytest.mark.parametrize(
    "silent",
    [pytest.param(0, id="at_once_control"), 1, pytest.param(6, id="three_minutes")],
)
async def test_lead_137_a_run_ends_when_the_switch_is_back_late(
    house: House, hass_storage: dict[str, Any], silent: int
) -> None:
    """HECS stops the pump it started, also when the switch is silent at first."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    await house.start(parts=[pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=10)
    await house.minutes(2)
    assert house.written() == [(ON, {"entity_id": PUMP})]
    await crash(house, hass_storage)
    if silent:
        house.hass.states.async_set(PUMP, "unavailable")
    await start_again(house)  # two minutes later
    await house.tick(silent)
    assert house.written() == [(ON, {"entity_id": PUMP})]
    house.calls.clear()
    house.hass.states.async_set(PUMP, "on")  # it never stopped running
    # The run ends after 10 minutes. The pump is back after 7 at the latest.
    await house.minutes(8)
    assert house.written() == [(OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
