# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a stop that a load refuses, answers late or got before HECS went away."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.loads import LoadController, LoadSpec

PUMP = LoadSpec("pump", "Pump", 1.0, min_on_s=900, min_off_s=600)
SUN = 3.0  # kW to spare, three times what the pump uses
HOUR = 3600


def _restarted(controller: LoadController) -> LoadController:
    again = LoadController(controller.spec)
    again.load(controller.dump())
    return again


def _orders(
    controller: LoadController,
    is_on: bool,
    first: int,
    last: int,
    spare: float,
    *,
    mode: str = loads.SOLAR,
    refuses: int = 0,
    **more: bool,
) -> list[tuple[int, bool]]:
    """Every order between two moments. The switch refuses the first ones it gets."""
    sent = []
    for ts in range(first, last, 30):
        controller.observe(ts, is_on)
        order = controller.decide(mode, ts, is_on, spare, **more).on
        if order is not None:
            sent.append((ts, order))
            if len(sent) > refuses:
                is_on = order
    return sent


def _by_hecs(spec: LoadSpec = PUMP) -> LoadController:
    """HECS started the pump on spare sun at 120 s. It was seen running at 1170 s."""
    controller = LoadController(spec)
    assert _orders(controller, False, 0, 1200, SUN) == [(120, True)]
    return controller


def _told_to_stop() -> LoadController:
    """The same pump, and HECS ordered it off at 1200 s."""
    controller = _by_hecs()
    controller.observe(1200, True)
    assert controller.decide(loads.OFF, 1200, True, SUN).on is False
    return controller


# -------------------------------------------------------------------- lead-111


@pytest.mark.parametrize(
    ("back", "off", "start"), [(4980, 6000, 6600), (1230, 1290, 1890)]
)
def test_lead_111_the_rest_counts_from_the_owners_own_stop(
    back: int, off: int, start: int
) -> None:
    """A pump rests after every stop, also after one that follows HECS being disabled."""
    controller = _told_to_stop()  # because HECS was disabled
    controller.ours = False  # it went off, so HECS let go of it
    again = _restarted(controller)
    # HECS is enabled again and finds it on: the owner started it. It is left alone.
    assert _orders(again, True, back, off, SUN) == []
    # Off by the owner. With 600 s of rest it may start 600 s later, and not before.
    assert _orders(again, False, off, off + HOUR, SUN) == [(start, True)]


def test_lead_111_control_the_rest_after_the_stop_at_disable() -> None:
    """When the owner left it off, the rest counts from the stop by HECS."""
    controller = _told_to_stop()
    controller.ours = False
    again = _restarted(controller)
    # Off since 1200 s, so with 600 s of rest it may start again at 1800 s.
    assert _orders(again, False, 1230, 3000, SUN) == [(1800, True)]


# --------------------------------------------------------------------- lead-25


@pytest.mark.parametrize("restart", [False, True])
def test_lead_25_a_stop_by_hand_after_a_refused_order_lasts_the_day(
    restart: bool,
) -> None:
    """An order to stop that never worked does not turn a later stop into HECS's."""
    controller = _told_to_stop()  # and the plug refused
    if restart:
        controller = _restarted(controller)
    # The sun is back at once and the pump runs on. A person stops it at 5010 s.
    assert _orders(controller, True, 1230, 5010, SUN) == []
    assert _orders(controller, False, 5010, 5010 + 5 * HOUR, SUN) == []
    controller.new_day()
    # A new day, a new chance. The sun was never seen to go, so it starts at once.
    assert _orders(controller, False, 90000, 90300, SUN) == [(90000, True)]


def test_lead_25_control_a_switch_that_shows_it_late_was_stopped_by_hecs() -> None:
    """The sun is back before the plug shows that it went off, 90 s after the order."""
    controller = _told_to_stop()
    assert _orders(controller, True, 1230, 1290, SUN) == []
    # Ordered off at 1200 s, so with 600 s of rest it may start again at 1800 s.
    assert _orders(controller, False, 1290, 3000, SUN) == [(1800, True)]


def test_lead_25_control_a_switch_that_was_away_was_stopped_by_hecs() -> None:
    """Nobody saw it on after the order, so it is not said to have refused."""
    controller = _told_to_stop()
    for ts in range(1230, 3000, 30):
        controller.observe(ts, None)
        assert controller.decide(loads.SOLAR, ts, None, SUN).on is None
    # It is back at 3000 s and off, long rested, and the sun never went.
    assert _orders(controller, False, 3000, 4000, SUN) == [(3000, True)]


# --------------------------------------------------------------------- lead-90

# Five orders a minute apart, and then one every ten minutes.
SLOWER = [0, 60, 120, 180, 240, 840, 1440, 2040, 2640, 3240]


@pytest.mark.parametrize("why", ["mode_off", "hours_over", "run_complete"])
def test_lead_90_a_load_that_never_goes_off_is_asked_less_often(why: str) -> None:
    """After five orders in a row that did not work, HECS asks every ten minutes."""
    # Seen on since 150 s, so at 1200 s it has run for 17.5 minutes.
    minutes = 17.5 if why == "run_complete" else 0
    controller = _by_hecs(LoadSpec("pump", "Pump", 1.0, daily_minutes=minutes))
    sent = _orders(
        controller,
        True,
        1200,
        1200 + HOUR,
        SUN,
        mode=loads.OFF if why == "mode_off" else loads.SOLAR,
        refuses=1000,
        allowed=why != "hours_over",
    )
    assert sent == [(1200 + after, False) for after in SLOWER]


def test_lead_90_a_step_that_comes_a_little_early_still_counts() -> None:
    """The steps are never exactly 30 seconds apart."""
    controller = _by_hecs()
    sent = []
    for step in range(12):
        ts = 1200 + step * 29.9
        controller.observe(ts, True)
        if controller.decide(loads.OFF, ts, True, 0.0).on is False:
            sent.append(step)
    assert sent == [0, 2, 4, 6, 8]


def test_lead_90_the_last_order_before_hecs_closes_is_always_given() -> None:
    """HECS has no later step to try again, so this order waits for nothing."""
    controller = _by_hecs()
    assert len(_orders(controller, True, 1200, 1800, SUN, mode="off", refuses=99)) == 5
    # Deleted or disabled between two steps, or in the middle of one.
    assert controller.decide(loads.OFF, 1775, True, 0.0).on is False
    controller.observe(1800, True)
    assert controller.decide(loads.OFF, 1801, True, 0.0).on is False


def test_lead_90_an_alarm_is_never_slowed_down() -> None:
    """While a smoke alarm sounds, the order to stop is given at every step."""
    controller = _by_hecs()
    assert len(_orders(controller, True, 1200, 1800, SUN, mode="off", refuses=99)) == 5
    for ts in range(1800, 2400, 30):
        controller.observe(ts, True)
        assert controller.stop(ts, True, "Alarm").on is False


def test_lead_90_a_new_reason_is_a_new_order() -> None:
    """The owner turns control off while HECS waits to ask again: it asks at once."""
    controller = _by_hecs()
    first = _orders(controller, True, 1200, 1800, SUN, refuses=99, allowed=False)
    assert len(first) == 5
    assert _orders(controller, True, 1800, 1860, SUN, mode=loads.OFF) == [(1800, False)]


def test_lead_90_a_plug_that_was_away_is_asked_when_it_is_back() -> None:
    """It could not answer before, and now it can."""
    controller = _by_hecs()
    assert len(_orders(controller, True, 1200, 1800, SUN, mode="off", refuses=99)) == 5
    controller.observe(1800, None)
    assert controller.decide(loads.OFF, 1800, None, SUN).on is None
    assert _orders(controller, True, 1830, 1890, SUN, mode=loads.OFF) == [(1830, False)]


def test_lead_90_a_stop_by_hand_between_two_orders_lasts_the_day() -> None:
    """HECS could not stop it, and minutes after its last order a person did."""
    controller = _by_hecs()
    assert len(_orders(controller, True, 1200, 1800, SUN, mode="off", refuses=99)) == 5
    assert _orders(controller, False, 1800, 1800 + 5 * HOUR, SUN) == []


def test_lead_90_control_a_load_that_answers_gets_one_order() -> None:
    """Nothing changes for a switch that does what it is told."""
    controller = _by_hecs()
    sent = _orders(controller, True, 1200, 1200 + HOUR, SUN, mode=loads.OFF)
    assert sent == [(1200, False)]


# --------------------------------------------------------------------- lead-83


def test_lead_83_a_refused_stop_is_asked_again_after_a_minute() -> None:
    """The shortest run protects a pump that did switch, not one that did not."""
    controller = _by_hecs()
    # The sun goes at 1200 s. After 300 s of cloud HECS orders it off, at 1500 s.
    sent = _orders(controller, True, 1200, 3600, 0.0, refuses=1)
    assert sent == [(1500, False), (1560, False)]


def test_lead_83_a_refused_stop_does_not_start_a_new_shortest_run() -> None:
    """The shortest run counts from the start, not from an order that did not work."""
    controller = LoadController(PUMP)
    assert _orders(controller, False, 0, 300, SUN) == [(120, True)]
    controller.observe(300, True)
    assert controller.decide(loads.OFF, 300, True, SUN).on is False  # refused
    # Back in solar mode without sun. On since 120 s, so 900 s of run end at 1020 s.
    assert _orders(controller, True, 330, 3000, 0.0) == [(1020, False)]


def test_lead_83_a_stop_lost_in_a_restart_is_asked_again() -> None:
    """HECS restarts just after the order, and finds the pump still running."""
    controller = _by_hecs()
    assert _orders(controller, True, 1200, 1530, 0.0, refuses=1) == [(1500, False)]
    again = _restarted(controller)
    # Back at 1800 s. It rides through 300 s of cloud, as after any restart.
    assert _orders(again, True, 1800, 3600, 0.0) == [(2100, False)]


def test_lead_83_a_load_that_never_goes_off_is_asked_less_often() -> None:
    """The slower pace also holds when the sun is what ended the run."""
    controller = _by_hecs()
    sent = _orders(controller, True, 1200, 1500 + HOUR, 0.0, refuses=1000)
    assert sent == [(1500 + after, False) for after in SLOWER]


def test_lead_83_control_a_real_stop_starts_the_rest_and_the_next_run() -> None:
    """After a stop that worked, the shortest rest and run count as before."""
    controller = _by_hecs()
    assert _orders(controller, True, 1200, 1560, 0.0) == [(1500, False)]
    # Off since 1500 s: 600 s of rest end at 2100 s.
    assert _orders(controller, False, 1560, 2130, SUN) == [(2100, True)]
    # On since 2100 s: with no sun at all it still runs its 900 s, until 3000 s.
    assert _orders(controller, True, 2130, 4000, 0.0) == [(3000, False)]
