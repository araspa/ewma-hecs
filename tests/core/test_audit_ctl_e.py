# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The export limit: a check on the meter that a power cut broke off starts again."""

from custom_components.hecs.core.curtail import Curtail

LIMIT = 5000.0  # the owner's export limit, in watts


def cut_short():
    """What is on disk when the power goes 30 seconds after HECS wrote its zero."""
    c = Curtail()
    for ts in (0, 60):
        write = c.decide(ts, enabled=True, sell=-0.05, grid_out=3.0, current=LIMIT)
    assert write is not None
    assert write.value == 0
    c.decide(90, enabled=True, sell=-0.05, grid_out=3.0, current=0.0)
    return c.dump()


def after(saved, grid_out, until=1800):
    """Start again at 120. Every write, and every (time, note) there was."""
    c = Curtail()
    c.load(saved)
    current, writes, notes = 0.0, [], []
    for ts in range(120, until, 10):
        write = c.decide(
            ts, enabled=True, sell=-0.05, grid_out=grid_out(ts), current=current
        )
        if write is not None:
            current = write.value
            writes.append((ts, write.value))
        notes.append((ts, c.note))
    return c, writes, notes


def test_gapcoord_04_a_check_broken_off_by_a_power_cut_starts_again():
    """HECS says that it stopped the selling only after the meter showed it."""
    c, writes, notes = after(cut_short(), lambda _: 3.0)
    # 3 kW goes out all the time, so at no moment has the selling stopped.
    said = [ts for ts, note in notes if note and note.startswith("Not selling")]
    assert said == []
    # The check of two minutes starts at 120 and is over at 240. Then the limit goes
    # back, once, and there is no other try that day.
    assert writes == [(240, LIMIT)]
    assert c.state == "failed"
    assert c.note is not None
    assert c.note.startswith("The export limit did not stop the selling")


def test_gapcoord_04_a_house_that_stopped_selling_keeps_its_zero():
    """After a power cut, a limit that works stays at zero with nothing written."""
    c, writes, notes = after(cut_short(), lambda _: 0.0)
    assert writes == []
    assert (c.state, c.saved) == ("on", LIMIT)
    # Three quiet readings, at 120, 130 and 140, prove it.
    assert notes[2] == (140, "Not selling while the price is below zero")


def test_gapcoord_04_a_meter_that_starts_late_is_no_proof_either_way():
    """While the grid meter is not back yet, HECS neither fails nor claims success."""
    c, writes, notes = after(cut_short(), lambda ts: None if ts < 720 else 0.0)
    # The meter is back after ten minutes. Until then nobody can tell.
    assert writes == []
    early = {note for ts, note in notes if ts < 720}
    assert early == {"Checking on the meter that selling has stopped"}
    assert notes[-1][1] == "Not selling while the price is below zero"
    assert c.saved == LIMIT


def test_gapcoord_04_a_late_meter_gets_the_whole_two_minutes():
    """The two minutes of the check start at the first reading of the grid meter."""
    _, writes, _ = after(cut_short(), lambda ts: None if ts < 720 else 3.0)
    # First reading at 720, and 720 + 120 = 840.
    assert writes == [(840, LIMIT)]
