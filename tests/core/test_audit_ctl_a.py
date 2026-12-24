# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit and the battery release: what the owner changed is left alone."""

from custom_components.hecs.core.curtail import Curtail, Write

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
