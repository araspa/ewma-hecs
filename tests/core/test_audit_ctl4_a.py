# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the owner reads about a battery order, for as long as it lasts."""

import pytest

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, SELF_USE

NOT_TAKEN = "The inverter did not take the order: no answer"
IGNORED = "The battery did not charge when asked"


def told(arrives, mode=CHARGE, until=3600):
    """Every text during an hour in which the battery does nothing, in order."""
    c = BatteryControl()
    if mode == SELF_USE:  # something to let go of
        c.want(-600, CHARGE, 3.0, 90, permitted=True)
    texts = []
    for ts in range(0, until, 30):
        # Letting go is only seen to fail while the grid still fills the battery.
        c.look(batt_in=3.0, batt_out=0.0, grid_in=5.0, grid_out=0.0, pv=0.0)
        c.check(ts, 0.0, 0.0, 50)
        texts.append(c.problem)
        if c.want(ts, mode, 3.0, 90, permitted=True) and not arrives(ts):
            c.failed("no answer")
        texts.append(c.problem)
    return list(dict.fromkeys(texts))


@pytest.mark.parametrize("mode", [CHARGE, SELF_USE])
def test_lead_92_an_order_that_never_arrived_keeps_one_wording(mode):
    """An hour without an answer is one problem, told in one way from the first try."""
    # By hand: tries at 0, 60 ... 240 are five, and then the battery was never asked.
    assert told(lambda _ts: False, mode) == [None, NOT_TAKEN]


def test_lead_92_an_order_that_was_ignored_is_told_as_before():
    """Five orders that arrived and did nothing: the battery did not do it."""
    assert told(lambda _ts: True) == [None, IGNORED]


def test_lead_92_the_wording_changes_when_the_cause_does():
    """The link comes back, but the battery still does nothing."""
    # By hand: the five quick tries fail. The next one, at 840 seconds, arrives.
    assert told(lambda ts: ts >= 600) == [None, NOT_TAKEN, IGNORED]
