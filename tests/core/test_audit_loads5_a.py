# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: who started a load when its switch is silent, and a run saved as partly seen."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.appliances import ApplianceTracker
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


def finished_run(*, gap: bool) -> ApplianceTracker:
    """A 2 kW run of an hour, with 20 minutes in it that nobody saw if `gap`."""
    tracker = ApplianceTracker()
    for minute in range(85):
        if gap and 30 <= minute < 50:
            continue
        tracker.update(minute * 60.0, 2000.0 if 10 <= minute < 70 else 0.0, 0.3)
    assert tracker.last_run is not None
    assert tracker.last_run.partly is gap
    return tracker


@pytest.mark.parametrize("gap", [False, True])
def test_lead_32_a_partly_seen_run_is_still_so_after_a_restart(gap: bool) -> None:
    """A run with a missing part does not turn into a whole one by a restart."""
    tracker = finished_run(gap=gap)
    again = ApplianceTracker()
    again.load(tracker.dump())
    assert again.last_run == tracker.last_run
    assert again.last_run is not None
    assert again.last_run.partly is gap


@pytest.mark.parametrize("extra", [{}, {"partly": None}, {"partly": "yes"}])
def test_lead_32_a_run_saved_by_an_older_version_still_loads(
    extra: dict[str, Any],
) -> None:
    """Without the mark, or with a damaged one, the saved run is kept as it was."""
    tracker = ApplianceTracker()
    tracker.load({"runs": 3, "last": [100.0, 3700.0, 2.0, 0.6], **extra})
    assert tracker.runs == 3
    assert tracker.last_run is not None
    assert (tracker.last_run.kwh, tracker.last_run.partly) == (2.0, False)


def test_lead_32_an_older_version_can_read_the_saved_run() -> None:
    """Version 2.1.10 takes a saved run only when it is a list of four numbers."""
    saved = finished_run(gap=True).dump()
    assert isinstance(saved["last"], list)
    assert len(saved["last"]) == 4
    assert ApplianceTracker().dump()["last"] is None
