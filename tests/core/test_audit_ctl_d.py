# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit: a value set by hand soon after a write is not written over."""

from custom_components.hecs.core.curtail import Curtail

LIMIT = 5000.0  # the owner's export limit, in watts
OWN = 3000.0  # what the owner sets by hand


def zero_at_60():
    """A Curtail that wrote its zero at 60 seconds."""
    c = Curtail()
    for ts in (0, 60):
        write = c.decide(ts, enabled=True, sell=-0.05, grid_out=2.0, current=LIMIT)
    assert write is not None
    assert write.value == 0
    return c


def run(c, reads, until=900):
    """Every write from 65 on, when selling pays again from 75."""
    writes = []
    for ts in range(65, until, 5):
        write = c.decide(
            ts,
            enabled=True,
            sell=0.05 if ts >= 75 else -0.05,
            grid_out=0.0,
            current=reads(ts),
        )
        if write is not None:
            writes.append((ts, write.value))
    return writes


def test_lead_34_a_change_by_hand_just_after_the_zero_is_kept():
    """A limit set by hand 10 seconds after HECS wrote zero is never written over."""
    c = zero_at_60()
    # The owner sets 3000 at 70. Selling pays from 75, so it has paid for the needed
    # minute at 135. That is 75 s after the write: too soon to say whose 3000 it is,
    # and nothing but the owner ever set 3000. So there is nothing to write.
    assert run(c, lambda ts: OWN if ts >= 70 else 0.0) == []
    assert (c.saved, c.pending) == (None, None)
    assert c.state == "off"


def test_lead_34_a_slow_inverter_still_gets_its_limit_back():
    """An inverter that shows 2500 on its way to zero gets the old limit back once."""
    c = zero_at_60()

    # 2500 until 150, then the zero HECS asked for: now it is known to be HECS's own.
    # From 155 the setting shows the 5000 that was put back.
    def reads(ts):
        return 2500.0 if ts < 150 else 0.0 if ts < 155 else LIMIT

    assert run(c, reads) == [(150, LIMIT)]
    assert (c.saved, c.pending) == (None, None)


def test_lead_34_the_normal_end_is_not_delayed():
    """With the zero in place, the limit is back a minute after selling pays."""
    c = zero_at_60()
    # Pays from 75, so the minute is over at 135.
    assert run(c, lambda ts: 0.0 if ts <= 135 else LIMIT) == [(135, LIMIT)]
