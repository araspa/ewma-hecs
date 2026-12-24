# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car whose plug report goes missing for a moment."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import ev
from custom_components.hecs.core.ev import CarController, CarSpec, CarState, SiteState

CAR = CarSpec("car", "Car")
RUNNING = CarState(True, True, kw=7.36, soc=60, home=True)
UNREAD = CarState(None, None, soc=60, home=True)


def site(ts: float) -> SiteState:
    return SiteState(ts=ts, export_kw=0.0, import_kw=7.86)


def charging() -> CarController:
    """HECS started a charge at 1 s and saw it run at 31 s."""
    controller = CarController(CAR)
    controller.decide(ev.NOW, CarState(True, False, soc=60, home=True), site(1), 0)
    controller.decide(ev.NOW, RUNNING, site(31), 0)
    assert controller.ours
    return controller


@pytest.mark.parametrize(
    ("car", "back_at", "stops"),
    [
        (UNREAD, 91, True),  # one or two missing reports are not an unplugged car
        (UNREAD, 151, True),  # 120 s after the car was last seen, the longest gap
        (UNREAD, 181, False),  # too long to know that it is the same charge
        (CarState(False, False, soc=60, home=True), 91, False),  # really unplugged
        (CarState(None, None, soc=60, home=True, continuing=False), 91, False),
    ],
)
def test_ev_02_a_short_plug_gap_keeps_our_charge(
    car: CarState, back_at: int, stops: bool
) -> None:
    """An unknown plug is no command and no new owner; then HECS can still stop."""
    controller = charging()
    for ts in range(61, back_at, 30):
        assert controller.decide(ev.NOW, car, site(ts), 0).on is None
    command = controller.decide(ev.OFF, RUNNING, site(back_at), 0)
    assert (command.on is False) is stops


def test_ev_02_a_plug_gap_is_not_a_replugged_car() -> None:
    """A car that keeps stopping itself is left alone until it is plugged in again."""
    controller = CarController(CAR)
    idle = CarState(True, False, soc=60, home=True)
    controller.outside_stops = 2
    controller.mode = ev.NOW
    controller.last_home_ts = 1
    assert controller.decide(ev.NOW, idle, site(31), 0).on is None
    controller.decide(ev.NOW, UNREAD, site(61), 0)
    assert controller.decide(ev.NOW, idle, site(91), 0).on is None
    out = CarState(False, False, soc=60, home=True)
    controller.decide(ev.NOW, out, site(121), 0)
    assert controller.decide(ev.NOW, idle, site(151), 0).on is True


def test_ev_02_all_reports_missing_at_once() -> None:
    """A car whose place and plug both go missing for a moment is still ours."""
    controller = charging()
    gone = CarState(None, None, home=None, ready=False)
    assert controller.decide(ev.NOW, gone, site(61), 0).on is None
    assert controller.decide(ev.OFF, RUNNING, site(91), 0).on is False
