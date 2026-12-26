# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit and the battery release: what the owner changed is left alone."""

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.curtail import Curtail, Write
from custom_components.hecs.core.planner import CHARGE, SELF_USE

LIMIT = 5000.0  # the owner's export limit, in watts
OWN = 3000.0  # what the owner sets by hand


def step(c, ts, current, enabled=True):
    return c.decide(ts, enabled=enabled, sell=-0.05, grid_out=0.0, current=current)


def holding():
    """A Curtail that wrote the zero at 60 and saw the selling stop at 80."""
    c = Curtail()
    step(c, 0, LIMIT)
    write = step(c, 60, LIMIT)
    assert write is not None
    assert write.value == 0
    for ts in (70, 75, 80):
        step(c, ts, 0.0)
    assert c.state == "on"
    return c


def test_control_10_control_off_leaves_a_hand_change_alone():
    """A limit the owner changed is never written again when Control goes off."""
    c = holding()
    # The owner sets 3000 at 300 and turns Control off at 310, four minutes after the
    # only write. HECS set 0 and saved 5000, so 3000 can only be the owner's.
    writes = [step(c, ts, OWN, enabled=False) for ts in range(310, 910, 30)]
    assert [w for w in writes if w is not None] == []
    assert c.state == "off"
    assert (c.saved, c.pending) == (None, None)
    assert c.note == "You changed the export limit, so HECS left it alone"


def test_control_10_putting_back_stops_at_a_hand_change():
    """While the old limit is being put back, a value the owner sets wins at once."""
    c = holding()
    write = step(c, 300, 0.0, enabled=False)
    assert write is not None
    assert write.value == LIMIT
    # The inverter still shows 0 at 330. The owner sets 3000 at 350, inside the two
    # minutes that HECS gives the inverter to settle.
    assert step(c, 330, 0.0, enabled=False) is None
    writes = [step(c, ts, OWN, enabled=False) for ts in range(360, 1500, 30)]
    assert [w for w in writes if w is not None] == []
    assert c.pending is None


def test_control_10_control_off_still_puts_back_a_limit_nobody_touched():
    """Without a change by hand, HECS puts back what it took, until it reads back."""
    c = holding()
    for ts, current, value in (
        (300, 0.0, LIMIT),  # Control goes off: at once
        (330, 0.0, None),
        (360, 0.0, LIMIT),  # still zero a minute later: again
        (390, LIMIT, None),
    ):
        write = step(c, ts, current, enabled=False)
        assert (write.value if write else None) == value
    assert c.pending is None


def test_control_10_a_limit_on_its_way_to_zero_is_still_put_back():
    """Right after a write an odd value may be the inverter's own, so HECS waits."""
    c = Curtail()
    step(c, 0, LIMIT)
    step(c, 60, LIMIT)
    # Control goes off 20 seconds after the zero, with the inverter halfway there.
    seen = [
        (ts, step(c, ts, current, enabled=False))
        for ts, current in ((80, 2500.0), (110, 0.0), (140, LIMIT), (170, LIMIT))
    ]
    values = [w.value for _, w in seen if w is not None]
    assert values == [LIMIT]
    assert c.pending is None


def test_planner_02_closing_leaves_a_hand_change_alone():
    """When HECS stops, only a limit that HECS set is put back."""
    c = holding()
    assert c.close(300, OWN) is None
    # Whose value it is stays open, so the next start can still look.
    assert c.dump()["saved"] == LIMIT


def test_planner_02_closing_puts_back_what_hecs_took():
    """When HECS stops, its own zero is replaced, also when it cannot be read."""
    for current in (0.0, None):
        c = holding()
        write = c.close(300, current)
        assert write == Write(LIMIT, "Putting your export limit back")
        # Not read back yet, so it stays owed. A second close writes it again.
        assert c.pending == LIMIT
        assert c.close(301, current) == write
        assert c.close(302, LIMIT) is None


def release(meters, until, step_s=30):
    """Charge at 3 kW from 0, let go at 600. Returns the control and the orders sent.

    `meters(ts)` gives battery in, battery out, grid in, grid out and sun, in kW.
    """
    c = BatteryControl()
    c.want(0, CHARGE, 3.0, 90, permitted=True)
    c.check(60, 3.0, 0.0, 50)
    sent = []
    for ts in range(600, until, step_s):
        batt_in, batt_out, grid_in, grid_out, pv = meters(ts)
        c.look(
            batt_in=batt_in,
            batt_out=batt_out,
            grid_in=grid_in,
            grid_out=grid_out,
            pv=pv,
        )
        c.check(ts, batt_in or 0.0, batt_out or 0.0, 50)
        if c.want(ts, SELF_USE, 0, 100, permitted=False) is not None:
            sent.append(ts - 600)
    return c, sent


def test_control_02_a_battery_that_keeps_charging_was_not_given_back():
    """A release is only believed once the grid no longer fills the battery."""
    # 3 kW into the battery, 5 kW from the grid, no sun: until 690 (90 s after).
    still = (3.0, 0.0, 5.0, 0.0, None)
    normal = (0.0, 2.0, 0.0, 0.0, None)
    c, sent = release(lambda ts: still if ts < 690 else normal, 1500)
    assert sent == [0, 60]
    assert (c.owned, c.problem) == (False, None)
    # Selling from the battery is no normal use either.
    selling = (0.0, 3.0, 0.0, 2.5, None)
    c, sent = release(lambda ts: selling, 720)
    assert sent == [0, 60]
    assert c.owned


def test_control_02_what_normal_use_does_is_not_taken_for_a_charge():
    """Sun into the battery, small powers and unknown meters end the release."""
    for name, meters in {
        "the sun fills it": (3.0, 0.0, 0.0, 0.5, 4.0),
        "the sun fills it while a cloud passes": (3.0, 0.0, 0.8, 0.0, 2.5),
        "a full house runs on it": (0.0, 3.0, 0.5, 0.0, 0.0),
        "no grid meter": (3.0, 0.0, None, None, 0.0),
        "no battery meter": (None, None, 5.0, 0.0, 0.0),
    }.items():
        c, sent = release(lambda _ts, seen=meters: seen, 900)
        assert sent == [0], name
        assert not c.owned, name


def test_control_02_a_release_that_never_works_is_told_once():
    """Five tries a minute apart, then the owner is told and it is ten minutes apart."""
    c, sent = release(lambda _ts: (3.0, 0.0, 5.0, 0.0, 0.0), 600 + 1800)
    assert sent == [0, 60, 120, 180, 240, 840, 1440]
    assert c.problem == "The battery did not return to normal when asked"
    assert c.owned
