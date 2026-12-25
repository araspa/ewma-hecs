# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stepping aside says how long it lasts, and a rounded raise is put back."""

from __future__ import annotations

import json

import pytest

from custom_components.hecs.core.outside import OutsideWatch
from custom_components.hecs.core.planner import SELF_USE
from custom_components.hecs.core.raised import Raised

DAY = 86400
ENDS = (
    "HECS is only watching for a day, then it tries again. "
    "Press Take control back to start sooner."
)


def charged_by_something_else() -> OutsideWatch:
    """Ten minutes of a steady 2 kW charge from the grid that HECS did not ask for."""
    watch = OutsideWatch()
    for minute in range(11):
        watch.update(
            minute * 60,
            mode=SELF_USE,
            in_control=True,
            battery_in=2.0,
            battery_out=0.0,
            grid_in=2.5,
            grid_out=0.0,
            soc=50 + minute * 0.2,
        )
    return watch


def ignored_three_times() -> OutsideWatch:
    """Three orders in ten minutes that the battery did not follow."""
    watch = OutsideWatch()
    for ts in (0, 300, 600):
        watch.gave_up(ts, "The battery did not charge when asked")
    return watch


def kept_without_its_reason() -> OutsideWatch:
    """A saved state that lost the sentence saying what was seen."""
    watch = OutsideWatch()
    watch.load({"aside_until": 600 + DAY})
    return watch


@pytest.mark.parametrize(
    ("watch", "seen"),
    [
        pytest.param(
            charged_by_something_else(),
            "Something else charged the battery from the grid at 2.0 kW for "
            "10 minutes, so ",
            id="charged",
        ),
        pytest.param(
            ignored_three_times(),
            "The battery did not follow HECS 3 times in a day. The last time: "
            "The battery did not charge when asked. ",
            id="ignored",
        ),
        pytest.param(
            kept_without_its_reason(),
            "Something else was steering the battery, so ",
            id="reason_lost",
        ),
    ],
)
def test_gapcar_01_the_reason_says_when_hecs_tries_again(
    watch: OutsideWatch, seen: str
) -> None:
    """HECS steers again by itself after a day, so the text must say so."""
    # Nobody presses anything: one second before the day is over HECS still
    # watches, and at the end of the day it does not.
    assert watch.aside(600 + DAY - 1)
    assert not watch.aside(600 + DAY)
    assert watch.reason(600) == seen + ENDS


def ticks(
    raised: Raised, start: int, stop: int, *, current: float, wanted: float | None
) -> list[tuple[int, float]]:
    """What is written while the device shows one value, asked every 30 seconds."""
    written = []
    for ts in range(start, stop, 30):
        value = raised.decide(ts, current=current, wanted=wanted)
        if value is not None:
            written.append((ts, value))
    return written


def restarted(raised: Raised) -> Raised:
    """The same setting after a restart, from what was saved."""
    again = Raised()
    again.load(json.loads(json.dumps(raised.dump())))
    return again


def assert_put_back(raised: Raised, ts: int, *, current: float, owner: float) -> None:
    """The owner's value is written once, seen, and nothing is held after it."""
    assert raised.decide(ts, current=current, wanted=None) == owner
    assert raised.decide(ts + 30, current=owner, wanted=None) is None
    assert not raised.held


# The control is a device that shows exactly what it was given.
SHOWS = pytest.mark.parametrize(
    "shows", [pytest.param(90, id="rounded"), pytest.param(92, id="exact")]
)


@SHOWS
def test_gapcoord_02_a_restart_before_the_rounded_value_shows(shows: float) -> None:
    """A rounded value first seen after a restart is not a change by hand."""
    raised = Raised()
    assert raised.decide(0, current=80, wanted=92) == 92
    again = restarted(raised)
    assert ticks(again, 600, 900, current=shows, wanted=92) == []
    assert again.saved == 80
    assert_put_back(again, 900, current=shows, owner=80)


@SHOWS
def test_gapcoord_02_a_sleeping_car_answers_late_with_a_rounded_value(
    shows: float,
) -> None:
    """A rounded value that shows long after the last write is not a change by hand."""
    raised = Raised()
    # The first write, then three more, two minutes apart. The car wakes at 1500.
    asleep = ticks(raised, 0, 1500, current=80, wanted=92)
    assert asleep == [(0, 92), (120, 92), (240, 92), (360, 92)]
    assert ticks(raised, 1500, 1800, current=shows, wanted=92) == []
    assert raised.saved == 80
    assert_put_back(raised, 1800, current=shows, owner=80)


@pytest.mark.parametrize(
    ("first", "wish", "then"),
    [
        pytest.param(90, 95, 94, id="rounded_near"),
        pytest.param(90, 98, 96, id="rounded_far"),
        pytest.param(92, 98, 98, id="exact"),
    ],
)
def test_gapcoord_02_a_higher_wish_after_a_rounded_value(
    first: float, wish: float, then: float
) -> None:
    """The rounded old value may show for a while after a new wish is written."""
    raised = Raised()
    assert raised.decide(0, current=80, wanted=92) == 92
    assert raised.decide(30, current=first, wanted=92) is None
    # Written at 60, and once more two minutes later, while the old value shows.
    in_flight = ticks(raised, 60, 240, current=first, wanted=wish)
    answered = ticks(raised, 240, 600, current=then, wanted=wish)
    assert raised.saved == 80
    assert in_flight == [(60, wish), (180, wish)]
    assert answered == []
    assert_put_back(raised, 600, current=then, owner=80)


@SHOWS
def test_gapcoord_02_put_back_before_the_rounded_value_was_known(shows: float) -> None:
    """The raise ends before the rounded value is seen: the owner's value goes back."""
    raised = Raised()
    assert raised.decide(0, current=80, wanted=92) == 92
    assert_put_back(raised, 30, current=shows, owner=80)
    raised = Raised()
    assert raised.decide(0, current=80, wanted=92) == 92
    assert_put_back(restarted(raised), 600, current=shows, owner=80)


def test_gapcoord_02_two_quick_wishes_before_the_device_answers() -> None:
    """A value HECS wrote is known as its own until a newer one is seen."""
    raised = Raised()
    assert raised.decide(0, current=70, wanted=85) == 85
    assert raised.decide(30, current=85, wanted=85) is None
    assert raised.decide(60, current=85, wanted=92) == 92
    # 100 is written at 90 and again at 210. The car shows 85 all that time, then
    # 92 for a minute and a half, and only then 100.
    in_flight = ticks(raised, 90, 240, current=85, wanted=100)
    in_flight += ticks(raised, 240, 330, current=92, wanted=100)
    answered = ticks(raised, 330, 600, current=100, wanted=100)
    assert raised.saved == 70
    assert in_flight == [(90, 100), (210, 100)]
    assert answered == []
    assert_put_back(raised, 600, current=100, owner=70)


def test_gapcoord_02_a_change_by_hand_near_the_raised_value_still_wins() -> None:
    """Once the raised value was seen, another value near it is the owner's."""
    # Changed to 88 while raised to 90.
    raised = Raised()
    assert raised.decide(0, current=70, wanted=90) == 90
    assert raised.decide(30, current=90, wanted=90) is None
    assert ticks(raised, 60, 600, current=88, wanted=90) == []
    assert not raised.held
    # Changed to 88 while the owner's 70 is on its way back.
    raised = Raised()
    assert raised.decide(0, current=70, wanted=90) == 90
    assert raised.decide(30, current=90, wanted=90) is None
    assert raised.decide(60, current=90, wanted=None) == 70
    assert ticks(raised, 90, 600, current=88, wanted=None) == []
    assert not raised.held
