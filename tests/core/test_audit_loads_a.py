# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: who owns a load after a restart, and how long a stopped load rests."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.loads import LoadController, LoadSpec

PUMP = LoadSpec("pump", "Pump", 1.0, min_on_s=900, min_off_s=1800)
SUN = 3.0  # kW to spare, three times what the pump uses


def _restarted(controller: LoadController) -> LoadController:
    again = LoadController(controller.spec)
    again.load(controller.dump())
    return again


def _running_for_hecs() -> LoadController:
    """HECS started the pump on spare sun at 120 s and saw it running at 150 s."""
    controller = LoadController(PUMP)
    controller.observe(0, False)
    assert controller.decide(loads.SOLAR, 0, False, SUN).on is None
    assert controller.decide(loads.SOLAR, 120, False, SUN).on is True
    controller.observe(150, True)
    assert controller.decide(loads.SOLAR, 150, True, SUN).on is None
    return controller


def _orders(
    controller: LoadController,
    is_on: bool,
    first: int,
    last: int,
    spare: float = SUN,
    mode: str = loads.SOLAR,
    **more: bool,
) -> list[tuple[int, bool]]:
    """Every order between two moments, for a switch that does what it is told."""
    sent = []
    for ts in range(first, last, 30):
        controller.observe(ts, is_on)
        order = controller.decide(mode, ts, is_on, spare, **more).on
        if order is not None:
            sent.append((ts, order))
            is_on = order
    return sent


# ------------------------------------------------------------------- control-03


@pytest.mark.parametrize("mode", [loads.OFF, loads.SOLAR])
def test_control_03_hand_start_after_two_restarts_is_left_alone(mode: str) -> None:
    """A load that was off when HECS came back is not HECS's to stop.

    Mode off is also what Watch only and Control off decide with.
    """
    controller = _restarted(_running_for_hecs())
    assert _orders(controller, False, 7200, 7500, spare=0.0) == []
    controller = _restarted(controller)  # Watch only was turned on
    assert _orders(controller, False, 7500, 7800, spare=0.0, mode=mode) == []
    # A person switches it on at 7800 s. No sun for more than an hour.
    assert _orders(controller, True, 7800, 12000, spare=0.0, mode=mode) == []


# -------------------------------------------------------------------- tests-01


@pytest.mark.parametrize("first", [[], [None], [None] * 10])
def test_tests_01_stop_by_hand_during_a_restart_lasts_the_day(
    first: list[None],
) -> None:
    """What a person turned off while HECS was away stays off for the day."""
    controller = _restarted(_running_for_hecs())
    for index, state in enumerate(first):  # the switch is not back yet
        controller.observe(6000 + 30 * index, state)
        assert controller.decide(loads.SOLAR, 6000 + 30 * index, state, SUN).on is None
    # Five hours of sun, far longer than the shortest rest of 30 minutes.
    assert _orders(controller, False, 7200, 7200 + 5 * 3600) == []
    controller.new_day()
    # A new day, a new chance: 120 s of steady sun and it starts.
    assert _orders(controller, False, 90000, 90300) == [(90120, True)]


def test_tests_01_stop_during_a_restart_ends_a_run_somebody_asked_for() -> None:
    """A stop by hand ends 'Run now', as it does without a restart."""
    for restart in (False, True):
        controller = LoadController(PUMP)
        controller.run_for(0, 600)
        controller.observe(0, False)
        assert controller.decide(loads.SOLAR, 0, False, 0.0).on is True
        controller.observe(30, True)
        if restart:
            controller = _restarted(controller)
        assert _orders(controller, False, 7200, 14400) == [], restart


def test_tests_01_control_stop_by_hand_without_a_restart() -> None:
    """Without a restart the same stop by hand already lasts the day."""
    controller = _running_for_hecs()
    assert _orders(controller, False, 7200, 7200 + 5 * 3600) == []


def test_tests_01_control_a_load_nobody_stopped_goes_on() -> None:
    """A load still on after a restart is HECS's: it runs on and HECS stops it."""
    controller = _restarted(_running_for_hecs())
    assert _orders(controller, True, 7200, 9000) == []
    # The sun goes at 9000 s. It rides through 300 s of cloud, then stops.
    assert _orders(controller, True, 9000, 9600, spare=0.0) == [(9300, False)]


def test_tests_01_control_a_stop_by_hecs_does_not_last_the_day() -> None:
    """A stop HECS asked for just before a restart is not a stop by hand."""
    controller = _running_for_hecs()
    controller.observe(1200, True)
    assert controller.decide(loads.OFF, 1200, True, SUN).on is False
    # Off since 1200 s, so with 1800 s of rest it may start again at 3000 s.
    again = _restarted(controller)
    assert _orders(again, False, 1500, 3300) == [(3000, True)]


def test_tests_01_control_a_load_hecs_never_started_may_start() -> None:
    """A load that was not HECS's before the restart is started as usual."""
    controller = LoadController(PUMP)
    controller.observe(0, False)
    again = _restarted(controller)
    # 120 s of steady sun first.
    assert _orders(again, False, 7200, 7500) == [(7320, True)]


# --------------------------------------------------------------------- lead-11


def test_lead_11_the_shortest_rest_counts_from_a_stop_by_hand() -> None:
    """A pump rests as long after a stop by hand as after a stop by HECS."""
    controller = LoadController(PUMP)
    assert _orders(controller, True, 0, 600) == []  # a person started it
    # Off since 600 s, so with 1800 s of rest it may start again at 2400 s.
    assert _orders(controller, False, 600, 3000) == [(2400, True)]


def test_lead_11_the_shortest_rest_also_holds_in_cheap_hours() -> None:
    """Cheap power does not shorten the rest after a stop by hand."""
    controller = LoadController(PUMP)
    more = {"mode": loads.CHEAP, "cheap": True}
    assert _orders(controller, True, 0, 600, **more) == []
    assert _orders(controller, False, 600, 3000, **more) == [(2400, True)]


def test_lead_11_control_the_shortest_rest_after_a_stop_by_hecs() -> None:
    """After its own stop HECS keeps the rest, counted from the order."""
    controller = _running_for_hecs()
    controller.observe(1200, True)
    assert controller.decide(loads.OFF, 1200, True, SUN).on is False
    controller.observe(1290, False)  # the switch took 90 s to say so
    # Ordered off at 1200 s, so with 1800 s of rest it may start at 3000 s.
    assert _orders(controller, False, 1320, 3300) == [(3000, True)]


def test_lead_11_control_a_load_that_was_never_seen_on_does_not_wait() -> None:
    """Without a stop there is no rest to wait for."""
    controller = LoadController(PUMP)
    assert _orders(controller, False, 0, 300) == [(120, True)]
