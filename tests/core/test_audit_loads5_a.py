# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: who started a load when its switch is silent."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.loads import LoadController, LoadSpec

PUMP = LoadSpec("pump", "Pump", 1.0, min_on_s=900, min_off_s=1800)


def asked_to_start() -> LoadController:
    """HECS gives the order to start at 120 seconds, and has not seen it on yet."""
    controller = LoadController(PUMP)
    controller.observe(0, False)
    controller.decide(loads.SOLAR, 0, False, 3.0)
    assert controller.decide(loads.SOLAR, 120, False, 3.0).on is True
    return controller


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("silent", [(), (300,), (300, 3600)])
def test_lead_137_a_silent_switch_does_not_decide_who_started_it(
    silent: tuple[int, ...], restart: bool
) -> None:
    """An unknown reading is no answer to the order, so the load stays HECS's to stop."""
    controller = asked_to_start()
    if restart:
        saved = controller.dump()
        controller = LoadController(PUMP)
        controller.load(saved)
    for ts in silent:
        controller.observe(ts, None)
        assert controller.decide(loads.OFF, ts, None, 0.0).on is None
    controller.observe(3630, True)
    assert controller.decide(loads.OFF, 3630, True, 0.0).on is False


@pytest.mark.parametrize("silent", [(), (300,), (300, 3600)])
def test_lead_137_a_start_that_failed_is_still_given_up(
    silent: tuple[int, ...],
) -> None:
    """Seen off long after the order, it did not start. A later start is a person's."""
    controller = asked_to_start()
    for ts in silent:
        controller.observe(ts, None)
    controller.observe(3630, False)
    controller.observe(3660, True)
    command = controller.decide(loads.OFF, 3660, True, 0.0)
    assert command.on is None
    assert command.reason == "Switched on by hand, so leaving it on"
