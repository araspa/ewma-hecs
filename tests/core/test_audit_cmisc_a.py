# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stepping aside says how long it lasts."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.outside import OutsideWatch
from custom_components.hecs.core.planner import SELF_USE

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
