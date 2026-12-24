# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Giving the battery back while its inverter cannot be reached."""

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, SELF_USE

DAY = 86400
AWAY = (None, None, 0.0, 0.0, 0.0)  # battery in, battery out, grid in, grid out, sun
STILL = (3.0, 0.0, 5.0, 0.0, 0.0)  # 3 kW into the battery, 5 kW from the grid


def let_go(meters, reached, until=DAY):
    """Charge at 3 kW, let go at 600. Returns the control and when it was asked."""
    c = BatteryControl()
    c.want(0, CHARGE, 3.0, 90, permitted=True)
    c.check(60, 3.0, 0.0, 50)
    sent = []
    for ts in range(0, until, 30):
        batt_in, batt_out, grid_in, grid_out, pv = meters(ts)
        c.look(
            batt_in=batt_in,
            batt_out=batt_out,
            grid_in=grid_in,
            grid_out=grid_out,
            pv=pv,
        )
        c.check(600 + ts, batt_in or 0.0, batt_out or 0.0, 50)
        if c.want(600 + ts, SELF_USE, 0, 100, permitted=False) is not None:
            sent.append(ts)
            if not reached(ts):
                c.failed("The inverter is not available")
    return c, sent


def test_judge_08_a_release_that_cannot_be_sent_slows_down():
    """After five tries HECS asks every ten minutes, also when no order arrives."""
    for meters in (AWAY, STILL):
        c, sent = let_go(lambda _ts, seen=meters: seen, lambda _ts: False)
        # Five tries a minute apart, then 840, 1440 ... 86040: 5 + 143 in one day.
        assert sent[:7] == [0, 60, 120, 180, 240, 840, 1440]
        assert len(sent) == 148
        assert c.owned
        assert c.problem


def test_judge_08_an_inverter_that_comes_back_is_asked_at_once():
    """The slow pace ends when the battery can be read again."""
    c, sent = let_go(
        lambda ts: AWAY if ts < 3000 else (0.0, 0.0, 0.5, 0.0, 0.0),
        lambda ts: ts >= 3000,
        until=6000,
    )
    # Away for 50 minutes. The first reading after that is at 3000.
    assert [ts for ts in sent if ts >= 3000] == [3000]
    assert not c.owned
