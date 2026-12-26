# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a person's stop during 'Run now', and runs that a restart cuts in two."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.appliances import ApplianceTracker
from custom_components.hecs.core.loads import LoadController, LoadSpec

PUMP = LoadSpec("pump", "Pump", 1.0, min_on_s=900, min_off_s=600)
SUN = 3.0  # kW to spare, three times what the pump uses
HOUR = 3600


def _restarted(controller: LoadController) -> LoadController:
    again = LoadController(controller.spec)
    again.load(controller.dump())
    return again


def _orders(
    controller: LoadController, is_on: bool, first: int, last: int, spare: float
) -> list[tuple[int, bool]]:
    """Every order between two moments, for a switch that does what it is told."""
    sent = []
    for ts in range(first, last, 30):
        controller.observe(ts, is_on)
        order = controller.decide(loads.SOLAR, ts, is_on, spare).on
        if order is not None:
            sent.append((ts, order))
            is_on = order
    return sent


def _by_hand() -> LoadController:
    """A person started the pump, and it has been seen running until 570 s."""
    controller = LoadController(PUMP)
    assert _orders(controller, True, 0, 600, 0.0) == []
    return controller


def _by_hecs() -> LoadController:
    """HECS started the pump on spare sun at 120 s. It ran until 570 s."""
    controller = LoadController(PUMP)
    assert _orders(controller, False, 0, 600, SUN) == [(120, True)]
    return controller


# ----------------------------------------------------------------------- ev-06


def test_ev_06_stop_by_hand_ends_run_now_on_a_load_started_by_hand() -> None:
    """What a person switches off during 'Run now' stays off for the day."""
    controller = _by_hand()
    controller.run_for(600, 120)  # until 7800 s
    assert _orders(controller, True, 600, 1200, 0.0) == []
    # Switched off by hand at 1200 s. Five hours of sun, past the end of the run.
    assert _orders(controller, False, 1200, 1200 + 5 * HOUR, SUN) == []
    controller.new_day()
    # A new day, a new chance: 120 s of steady sun and it starts.
    assert _orders(controller, False, 90000, 90300, SUN) == [(90120, True)]


def test_ev_06_control_stop_by_hand_ends_run_now_on_a_load_hecs_started() -> None:
    """The same stop already lasts the day when 'Run now' itself started the pump."""
    controller = LoadController(PUMP)
    controller.run_for(0, 120)
    assert _orders(controller, False, 0, 1200, 0.0) == [(0, True)]
    assert _orders(controller, False, 1200, 1200 + 5 * HOUR, SUN) == []


def test_ev_06_control_a_load_started_by_hand_outlives_run_now() -> None:
    """When the asked run is over, HECS leaves on what a person switched on."""
    controller = _by_hand()
    controller.run_for(600, 20)  # until 1800 s
    assert _orders(controller, True, 600, 7200, 0.0) == []


@pytest.mark.parametrize("start", [_by_hand, _by_hecs])
def test_ev_06_run_now_after_a_stop_by_hand_runs(start) -> None:
    """The last wish counts: off by hand and then 'Run now' runs the load."""
    controller = start()
    # Off by hand at 610 s and 'Run now' for 20 minutes at 620 s. The next look at
    # the switch is at 630 s, and the first look after the end (1820 s) at 1830 s.
    controller.run_for(620, 20)
    assert _orders(controller, False, 630, 5400, 0.0) == [(630, True), (1830, False)]


def test_ev_06_stop_by_hand_during_a_restart_ends_run_now() -> None:
    """The same stop lasts the day when HECS was restarting at that moment."""
    controller = _by_hand()
    controller.run_for(600, 600)  # until 36600 s
    assert _orders(controller, True, 600, 1200, 0.0) == []
    again = _restarted(controller)
    assert _orders(again, False, 7200, 7200 + 5 * HOUR, SUN) == []


def test_ev_06_control_run_now_that_waits_for_power_survives_a_restart() -> None:
    """A run that could not start yet was not stopped by anybody."""
    controller = LoadController(PUMP)
    controller.run_for(0, 600)
    controller.observe(0, False)
    assert controller.decide(loads.SOLAR, 0, False, 0.0, room_kw=0.0).on is None
    again = _restarted(controller)
    assert _orders(again, False, 7200, 7500, 0.0) == [(7200, True)]


@pytest.mark.parametrize("restart", [True, False])
def test_ev_06_control_a_stop_after_the_asked_run_is_only_a_stop(restart: bool) -> None:
    """Once the asked run is over, the load is the person's again, not a hand-off."""
    controller = _by_hand()
    controller.run_for(600, 20)  # until 1800 s
    assert _orders(controller, True, 600, 1200, 0.0) == []
    if restart:
        controller = _restarted(controller)
    else:
        assert _orders(controller, True, 1200, 7200, 0.0) == []
    # Off since 7200 s, so with 600 s of rest it may start on the sun at 7800 s.
    assert _orders(controller, False, 7200, 9000, SUN) == [(7800, True)]


# ----------------------------------------------------------------------- ev-07


def test_ev_07_hand_start_after_a_restart_is_left_on() -> None:
    """A load found off after a restart is no longer HECS's to stop."""
    again = _restarted(_by_hecs())
    assert _orders(again, False, 1200, 1800, 0.0) == []  # off, and no sun
    # A person switches it on at 1800 s. No sun for the next two hours.
    assert _orders(again, True, 1800, 9000, 0.0) == []


def test_ev_07_stop_by_hand_during_a_restart_lasts_the_day() -> None:
    """A stop by hand while HECS restarts is kept, however much sun there is."""
    again = _restarted(_by_hecs())
    assert _orders(again, False, 1200, 1200 + 5 * HOUR, SUN) == []


# ----------------------------------------------------------------------- ev-13


@pytest.mark.parametrize("restart", [True, False])
def test_ev_13_the_shortest_rest_survives_a_restart(restart: bool) -> None:
    """A pump that HECS stopped rests its 10 minutes, also over a restart."""
    controller = _by_hecs()
    assert _orders(controller, True, 600, 1200, SUN) == []
    controller.observe(1200, True)
    assert controller.decide(loads.OFF, 1200, True, SUN).on is False
    if restart:
        controller = _restarted(controller)
    # Off since 1200 s, so with 600 s of rest it may start again at 1800 s.
    assert _orders(controller, False, 1230, 2400, SUN) == [(1800, True)]


# --------------------------------------------------------------------- lead-12


def _feed(
    tracker: ApplianceTracker, first: int, last: int, watts: float | None
) -> None:
    for ts in range(first, last, 30):
        tracker.update(ts, watts, 0.30)


def _knows_the_washer() -> ApplianceTracker:
    """One whole run seen: 1 kW from 600 s to 11400 s is 3 kWh in 10800 s."""
    tracker = ApplianceTracker()
    _feed(tracker, 0, 600, 0.0)
    _feed(tracker, 600, 11400, 1000.0)
    _feed(tracker, 11400, 12000, 0.0)
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    assert tracker.typical_s.get(0.0) == pytest.approx(10800, abs=60)
    return tracker


def _reloaded(tracker: ApplianceTracker) -> ApplianceTracker:
    again = ApplianceTracker()
    again.load(tracker.dump())
    return again


@pytest.mark.parametrize("pause_s", [0, 30, 120, 270])
def test_lead_12_a_run_cut_by_a_restart_does_not_teach(pause_s: int) -> None:
    """The end of a run is not a run, also when the washer pauses at the restart."""
    tracker = _knows_the_washer()
    _feed(tracker, 20000, 26480, 1000.0)
    again = _reloaded(tracker)  # 6480 s into a run of 10800 s
    _feed(again, 26480, 26480 + pause_s, 0.0)
    _feed(again, 26480 + pause_s, 30800, 1000.0)
    _feed(again, 30800, 31400, 0.0)
    assert again.runs == 2  # it is still counted and shown
    # 4320 s at 1 kW is 1.2 kWh. Teaching that would pull 3.0 kWh down.
    assert again.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    assert again.typical_s.get(0.0) == pytest.approx(10800, abs=60)


@pytest.mark.parametrize("pause_s", [0, 120])
def test_lead_12_a_run_that_began_unseen_does_not_teach(pause_s: int) -> None:
    """The same holds when the plug was silent while the run began."""
    tracker = _knows_the_washer()
    _feed(tracker, 12000, 20000, 0.0)
    _feed(tracker, 20000, 26480, None)
    _feed(tracker, 26480, 26480 + pause_s, 0.0)
    _feed(tracker, 26480 + pause_s, 30800, 1000.0)
    _feed(tracker, 30800, 31400, 0.0)
    assert tracker.runs == 2
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    assert tracker.typical_s.get(0.0) == pytest.approx(10800, abs=60)


@pytest.mark.parametrize("restart", [True, False])
def test_lead_12_control_a_whole_run_after_a_restart_teaches(restart: bool) -> None:
    """Quiet for as long as ends a run means that the next run starts afresh."""
    tracker = _knows_the_washer()
    if restart:
        tracker = _reloaded(tracker)
    _feed(tracker, 12000, 12330, 0.0)  # 300 s of quiet seen
    _feed(tracker, 12330, 15930, 1000.0)  # one hour, 1 kWh
    _feed(tracker, 15930, 16530, 0.0)
    assert tracker.runs == 2
    assert tracker.typical_kwh.n == 2
    assert tracker.typical_kwh.get(0.0) < 2.7  # towards 1 kWh
