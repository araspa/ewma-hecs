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
