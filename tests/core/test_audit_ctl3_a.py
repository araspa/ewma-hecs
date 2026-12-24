# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit check while the grid meter gives no reading."""

import pytest

from custom_components.hecs.core.curtail import Curtail

LIMIT = 5000.0  # the owner's export limit, in watts


def run(grid_out, until=900):
    """A price below zero from 0 s on. Every write as (time, value)."""
    c = Curtail()
    current, writes = LIMIT, []
    for ts in range(0, until, 10):
        write = c.decide(
            ts, enabled=True, sell=-0.05, grid_out=grid_out(ts), current=current
        )
        if write is not None:
            current = write.value
            writes.append((ts, write.value))
    return c, writes


def test_lead_71_a_meter_that_is_away_is_no_failed_check():
    """While the grid meter gives no reading, HECS does not say the limit failed."""
    # The zero goes out at 60. No reading from 70 to 200, then nothing is sold.
    c, writes = run(lambda ts: None if 70 <= ts <= 200 else 0.0)
    assert writes == [(60, 0.0)]
    assert c.state == "on"
    assert c.note == "Not selling while the price is below zero"
    assert c.saved == LIMIT


@pytest.mark.parametrize(
    ("away", "back_at"),
    [
        # Never away: two minutes after the zero at 60.
        ((), 180),
        # Away from 70 to 200, back at 210: 10 s were seen before the gap, so the
        # other 110 s end at 320.
        (range(70, 210, 10), 320),
        # Every other reading is missing, from 70 on. Of each 20 s only 10 count, so
        # two minutes of readings take four: 60 + 240 = 300.
        (range(70, 900, 20), 300),
    ],
)
def test_lead_71_a_limit_that_does_not_work_is_still_found(away, back_at):
    """Two minutes of readings that show a sale end the check, with or without a gap."""
    c, writes = run(lambda ts: None if ts in away else 2.5)
    assert writes == [(60, 0.0), (back_at, LIMIT)]
    assert c.state == "failed"
    assert c.note is not None
    assert c.note.startswith("The export limit did not stop the selling")


def test_lead_71_a_price_that_pays_again_ends_a_check_without_a_meter():
    """A zero that could not be checked never stays after the price has recovered."""
    c = Curtail()
    current, writes = LIMIT, []
    for ts in range(0, 900, 10):
        write = c.decide(
            ts,
            enabled=True,
            sell=-0.05 if ts < 400 else 0.05,
            grid_out=None if ts >= 70 else 2.5,
            current=current,
        )
        if write is not None:
            current = write.value
            writes.append((ts, write.value))
    # Selling pays from 400 on, and must pay for a minute.
    assert writes == [(60, 0.0), (460, LIMIT)]
    assert c.state == "off"
    assert c.note is None
