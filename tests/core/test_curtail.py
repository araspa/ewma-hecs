# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import math

import pytest

from custom_components.hecs.core import curtail
from custom_components.hecs.core.curtail import Curtail, Write

LIMIT = 5000.0  # the owner's export limit, in watts


def step(c, ts, sell=-0.05, grid_out=0.0, current=LIMIT, enabled=True):
    return c.decide(ts, enabled=enabled, sell=sell, grid_out=grid_out, current=current)


def started(ts=60):
    """A Curtail that has just written the zero at `ts`."""
    c = Curtail()
    assert step(c, ts - 60) is None
    assert step(c, ts) == Write(0.0, curtail.START_REASON)
    return c


def on(ts=60):
    """A Curtail whose test has passed, at ts + 20."""
    c = started(ts)
    for t in (ts + 10, ts + 15, ts + 20):
        assert step(c, t, current=0.0) is None
    assert c.state == "on"
    return c


def test_starts_after_a_minute_below_zero():
    c = Curtail()
    assert c.state == "off"
    assert c.note is None
    assert not c.active
    assert step(c, 0) is None
    assert c.state == "waiting"
    assert c.note == curtail.WAITING_NOTE
    assert step(c, 59) is None
    write = step(c, 60)
    assert write == Write(
        0, "Selling costs money right now, so nothing is sent to the grid"
    )
    assert c.state == "testing"
    assert c.active
    assert c.note == "Checking on the meter that selling has stopped"
    assert c.saved == LIMIT


def test_unknown_or_paying_price_resets_the_start():
    c = Curtail()
    step(c, 0)
    step(c, 30, sell=None)
    assert c.state == "off"
    assert step(c, 40) is None
    assert step(c, 99) is None
    step(c, 100, sell=0.0)
    assert step(c, 110) is None
    assert step(c, 170) is not None


def test_never_starts_when_the_owner_already_blocks_selling():
    c = Curtail()
    for ts in range(0, 300, 30):
        assert step(c, ts, current=0.0) is None
    assert c.state == "off"
    assert step(c, 300, current=-1.0) is None


def test_waits_while_the_setting_is_unknown():
    c = Curtail()
    step(c, 0, current=None)
    assert step(c, 120, current=None) is None
    assert c.state == "waiting"
    assert step(c, 130) == Write(0.0, curtail.START_REASON)


def test_the_test_passes_on_three_quiet_readings_in_a_row():
    c = started()
    assert step(c, 70, current=0.0, grid_out=0.1) is None
    assert step(c, 75, current=0.0, grid_out=0.15) is None
    assert step(c, 80, current=0.0, grid_out=0.5) is None
    assert step(c, 85, current=0.0, grid_out=None) is None
    assert c.state == "testing"
    for ts in (90, 95):
        step(c, ts, current=0.0)
    assert c.state == "testing"
    step(c, 100, current=0.0)
    assert c.state == "on"
    assert c.active
    assert c.note == "Not selling while the price is below zero"


def test_the_test_fails_after_two_minutes_and_puts_the_limit_back():
    c = started(60)
    assert step(c, 100, current=0.0, grid_out=2.0) is None
    assert step(c, 179, current=0.0, grid_out=2.0) is None
    write = step(c, 180, current=0.0, grid_out=2.0)
    assert write == Write(LIMIT, curtail.BACK_REASON)
    assert c.state == "failed"
    assert not c.active
    assert c.note == (
        "The export limit did not stop the selling, so it was put back. "
        "Check the setting you picked."
    )
    # No more tries that day, even with the price still below zero.
    assert step(c, 200, current=LIMIT) is None
    for ts in range(300, 3000, 60):
        assert step(c, ts, current=LIMIT) is None
    assert c.state == "failed"


def test_new_day_allows_another_try():
    c = started(60)
    step(c, 180, current=0.0, grid_out=2.0)
    step(c, 190, current=LIMIT)
    c.new_day()
    assert c.state == "off"
    assert c.note is None
    step(c, 200)
    assert step(c, 260) == Write(0.0, curtail.START_REASON)


def test_new_day_leaves_a_running_hold_alone():
    c = on()
    c.new_day()
    assert c.state == "on"


def test_ends_after_a_minute_of_selling_paying_and_keeps_writing_until_it_reads():
    c = on(60)
    assert step(c, 100, sell=0.0, current=0.0) is None
    assert step(c, 159, sell=0.01, current=0.0) is None
    write = step(c, 160, sell=0.01, current=0.0)
    assert write == Write(LIMIT, "Selling pays again, so your export limit is back")
    assert c.state == "off"
    assert c.note is None
    assert step(c, 200, sell=0.1, current=0.0) is None
    assert step(c, 220, sell=0.1, current=0.0) == Write(LIMIT, curtail.BACK_REASON)
    assert step(c, 230, sell=0.1, current=LIMIT * 1.009) is None
    assert c.pending is None
    assert step(c, 400, sell=0.1, current=LIMIT) is None


def test_a_price_dip_resets_the_end():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    step(c, 140, sell=-0.1, current=0.0)
    assert step(c, 170, sell=0.1, current=0.0) is None
    assert step(c, 229, sell=0.1, current=0.0) is None
    assert step(c, 230, sell=0.1, current=0.0) is not None


def test_price_unknown_for_fifteen_minutes_ends_it():
    c = on(60)
    assert step(c, 100, sell=None, current=0.0) is None
    assert step(c, 999, sell=None, current=0.0) is None
    assert step(c, 1000, sell=None, current=0.0) == Write(LIMIT, curtail.END_REASON)


def test_a_known_price_resets_the_unknown_clock():
    c = on(60)
    step(c, 100, sell=None, current=0.0)
    step(c, 500, sell=-0.1, current=0.0)
    assert step(c, 600, sell=None, current=0.0) is None
    assert step(c, 1400, sell=None, current=0.0) is None
    assert step(c, 1500, sell=None, current=0.0) is not None


def test_restore_says_so_after_five_writes_and_keeps_trying_slowly():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    writes = {160: step(c, 160, sell=0.1, current=0.0)}
    writes |= {t: step(c, t, sell=0.1, current=0.0) for t in range(170, 3000, 10)}
    sent = [t for t, w in writes.items() if w is not None]
    # five quick tries a minute apart, then one every quarter of an hour
    assert sent == [160, 220, 280, 340, 400, 460, 1360, 2260]
    assert all(writes[t].value == LIMIT for t in sent)
    assert c.pending == LIMIT  # never given up: a limit left at zero wastes the sun
    assert c.note == (
        "The export limit could not be put back to 5000 yet. "
        "HECS keeps trying. You can also set it by hand."
    )


def test_the_slow_tries_stop_and_the_message_goes_once_it_reads_back():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    for t in range(160, 1400, 10):
        step(c, t, sell=0.1, current=0.0)
    assert c.note is not None
    assert step(c, 1400, sell=0.1, current=LIMIT) is None
    assert c.pending is None
    assert c.note is None
    for t in range(1410, 4000, 60):
        assert step(c, t, sell=0.1, current=LIMIT) is None


def test_restore_waits_for_an_unknown_setting():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    step(c, 160, sell=0.1, current=0.0)
    assert step(c, 230, sell=0.1, current=None) == Write(LIMIT, curtail.BACK_REASON)


def test_restore_stops_when_somebody_sets_their_own_value():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    step(c, 160, sell=0.1, current=0.0)
    assert step(c, 300, sell=0.1, current=3000.0) is None
    assert c.pending is None
    assert step(c, 400, sell=0.1, current=0.0) is None


def test_no_new_start_while_the_limit_is_being_put_back():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    step(c, 160, sell=0.1, current=0.0)
    assert step(c, 170, current=0.0) is None
    assert step(c, 230, current=0.0) == Write(LIMIT, curtail.BACK_REASON)
    # The price stayed below zero all along, so the read-back lets it start again.
    assert step(c, 235) == Write(0.0, curtail.START_REASON)
    assert c.pending is None


def test_a_change_by_hand_is_left_alone_until_the_price_recovers():
    c = on(60)
    assert step(c, 200, current=3000.0) is None
    assert c.active  # it has to stay for a minute first
    assert step(c, 260, current=3000.0) is None
    assert c.state == "off"
    assert not c.active
    assert c.saved is None
    assert c.note == "You changed the export limit, so HECS left it alone"
    for ts in range(270, 1000, 30):
        assert step(c, ts, current=3000.0) is None
    step(c, 1000, sell=0.0, current=3000.0)
    assert c.note is None
    step(c, 1010, current=3000.0)
    assert step(c, 1070, current=3000.0) == Write(0.0, curtail.START_REASON)
    assert c.saved == 3000.0


def test_a_value_on_the_way_just_after_the_write_is_not_a_change_by_hand():
    c = started(60)
    # The inverter ramps down for a while after the write.
    for ts, shown in ((70, 4000.0), (90, 2500.0), (120, 900.0), (150, 300.0)):
        assert step(c, ts, grid_out=1.0, current=shown) is None
        assert c.active
        assert not c.blocked
    for ts in (160, 165, 170):
        assert step(c, ts, current=0.0) is None
    assert c.state == "on"
    assert c.saved == LIMIT


def test_a_passing_odd_value_while_on_is_forgotten():
    c = on(60)
    assert step(c, 200, current=3000.0) is None
    assert step(c, 230, current=0.0) is None
    assert step(c, 250, current=3000.0) is None
    assert step(c, 290, current=3000.0) is None
    assert c.active  # the odd run started again at 250
    assert step(c, 310, current=3000.0) is None
    assert not c.active
    assert c.blocked


def test_an_inverter_that_cannot_go_to_zero_still_counts_as_stopped():
    c = started(60)
    # 2% of the owner's limit is the lowest this inverter does.
    for ts in (70, 75, 80):
        assert step(c, ts, current=100.0) is None
    assert c.state == "on"
    for ts in range(100, 2000, 60):
        assert step(c, ts, current=100.0) is None
    assert c.state == "on"
    assert not c.blocked
    # and when the price recovers, that low value is not taken for the owner's
    step(c, 2000, sell=0.1, current=100.0)
    assert step(c, 2060, sell=0.1, current=100.0) == Write(LIMIT, curtail.END_REASON)
    assert step(c, 2120, sell=0.1, current=100.0) == Write(LIMIT, curtail.BACK_REASON)
    assert step(c, 2130, sell=0.1, current=LIMIT) is None
    assert c.pending is None


def test_a_change_by_hand_while_testing_is_left_alone():
    c = started(60)
    assert step(c, 70, grid_out=1.0, current=3000.0) is None
    assert c.state == "testing"  # could still be the inverter on its way
    assert step(c, 180, grid_out=1.0, current=3000.0) is None
    assert c.state == "testing"  # the failed test waits while this is found out
    assert step(c, 240, grid_out=1.0, current=3000.0) is None
    assert c.state == "off"
    assert c.blocked
    assert c.pending is None  # and their value is never written over


def test_a_change_by_hand_wins_over_the_end():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    assert step(c, 200, sell=0.1, current=3000.0) is None
    assert step(c, 260, sell=0.1, current=3000.0) is None
    assert c.state == "off"
    assert c.pending is None
    for ts in range(270, 2000, 30):
        assert step(c, ts, sell=0.1, current=3000.0) is None


def test_a_zero_that_does_not_stick_is_written_again_then_fails():
    c = started(60)
    assert step(c, 70) is None  # still reads the old value, too soon to rewrite
    writes = [step(c, t) for t in range(80, 1000, 10)]
    writes = [w for w in writes if w is not None]
    assert writes[:3] == [Write(0.0, curtail.START_REASON)] * 3
    assert writes[3] == Write(LIMIT, curtail.BACK_REASON)
    assert len(writes) == 4
    assert c.state == "failed"
    assert c.note == curtail.STUCK_NOTE
    assert "put back" in c.note


def test_a_zero_that_bounces_back_while_on_is_tested_again():
    c = on(60)
    assert step(c, 120, grid_out=2.0) == Write(0.0, curtail.START_REASON)
    assert c.state == "testing"
    for ts in (125, 130, 135):
        step(c, ts, current=0.0)
    assert c.state == "on"


def test_switching_off_puts_the_limit_back_until_it_reads_back():
    c = on(60)
    assert step(c, 100, current=0.0, enabled=False) == Write(
        LIMIT, "Putting your export limit back"
    )
    assert c.state == "off"
    assert c.saved is None
    # The first write got lost: it is written again, a minute apart.
    assert step(c, 130, current=0.0, enabled=False) is None
    assert step(c, 160, current=0.0, enabled=False) == Write(LIMIT, curtail.BACK_REASON)
    assert step(c, 190, current=LIMIT, enabled=False) is None
    assert c.pending is None
    for ts in range(200, 2000, 30):
        assert step(c, ts, current=LIMIT, enabled=False) is None


def test_switching_off_never_leaves_the_limit_at_zero():
    c = on(60)
    step(c, 100, current=0.0, enabled=False)
    sent = [
        ts
        for ts in range(110, 4000, 10)
        if step(c, ts, current=0.0, enabled=False) is not None
    ]
    assert sent[:5] == [160, 220, 280, 340, 400]
    assert sent[5:] == [1300, 2200, 3100]
    assert c.pending == LIMIT


def test_switching_off_while_putting_back_writes_once_more():
    c = on(60)
    step(c, 100, sell=0.1, current=0.0)
    step(c, 160, sell=0.1, current=0.0)
    assert step(c, 170, current=0.0, enabled=False) is None  # one is on its way
    assert step(c, 220, current=0.0, enabled=False) == Write(LIMIT, curtail.BACK_REASON)
    assert step(c, 230, current=LIMIT, enabled=False) is None
    assert c.pending is None


def test_switching_off_while_off_does_nothing():
    c = Curtail()
    step(c, 0)
    assert step(c, 30, enabled=False) is None
    assert c.state == "off"
    assert step(c, 60) is None  # the minute starts again


def test_switching_off_keeps_a_failure_for_the_day():
    c = started(60)
    step(c, 180, current=0.0, grid_out=2.0)
    step(c, 190, current=LIMIT)
    assert step(c, 200, enabled=False) is None
    assert c.state == "failed"


def test_broken_readings_count_as_unknown():
    c = Curtail()
    step(c, 0, sell=math.nan)
    assert c.state == "off"
    step(c, 0)
    assert step(c, 60, current=math.inf) is None
    assert c.state == "waiting"


def test_restart_while_on_carries_on_and_ends_well():
    c = on(60)
    saved = c.dump()
    again = Curtail()
    again.load(saved)
    assert again.state == "on"
    assert again.active
    assert step(again, 1000, sell=0.1, current=0.0) is None
    assert step(again, 1060, sell=0.1, current=0.0) == Write(LIMIT, curtail.END_REASON)


def test_restart_while_testing_tests_again():
    c = started(60)
    again = Curtail()
    again.load(c.dump())
    assert again.state == "testing"
    assert step(again, 5000, current=0.0, grid_out=3.0) is None
    assert again.state == "testing"
    for ts in (5010, 5015, 5020):
        assert step(again, ts, current=0.0) is None
    assert again.state == "on"


def test_restart_after_switch_off_lets_it_be_put_back():
    c = on(60)
    again = Curtail()
    again.load(c.dump())
    assert step(again, 9000, current=0.0, enabled=False) == Write(
        LIMIT, curtail.BACK_REASON
    )


def test_restart_keeps_the_retry_counts_and_the_failure():
    c = started(60)
    for t in range(80, 190, 10):
        step(c, t)
    assert c.rewrites == 2
    again = Curtail()
    again.load(c.dump())
    assert again.rewrites == 2
    step(c, 300, current=0.0, grid_out=2.0)
    failed = Curtail()
    failed.load(c.dump())
    assert failed.state == "failed"
    assert failed.note == c.note
    assert failed.pending == LIMIT
    assert failed.restores == 1


def test_restart_while_blocked_stays_blocked():
    c = on(60)
    step(c, 200, current=3000.0)
    step(c, 260, current=3000.0)
    again = Curtail()
    again.load(c.dump())
    assert again.blocked
    step(again, 200, current=3000.0)
    assert step(again, 300, current=3000.0) is None


@pytest.mark.parametrize(
    "data",
    [
        None,
        "junk",
        [],
        {},
        {"state": "on"},
        {"state": "on", "saved": math.nan},
        {"state": "on", "saved": -5},
        {"state": "on", "saved": True},
        {"state": "dancing", "saved": 100.0},
        {"state": 7, "rewrites": "x", "restores": math.inf, "message": 3},
        {"state": "off", "saved": 100, "rewrites": 99, "restores": -4},
    ],
)
def test_load_survives_garbage(data):
    c = Curtail()
    c.load(data)
    assert c.state in curtail.STATES
    assert not c.active
    assert c.saved is None
    assert 0 <= c.rewrites <= curtail.MAX_REWRITES
    assert 0 <= c.restores <= curtail.MAX_RESTORES
    assert c.note is None or isinstance(c.note, str)
    step(c, 0)
    assert step(c, 60) == Write(0.0, curtail.START_REASON)


def test_dump_is_plain_data():
    c = on(60)
    assert c.dump() == {
        "state": "on",
        "saved": LIMIT,
        "pending": None,
        "rewrites": 0,
        "restores": 0,
        "blocked": False,
        "message": None,
    }


def test_an_active_state_without_a_saved_value_lets_go():
    c = Curtail(_state="on")
    assert step(c, 0, current=0.0) is None
    assert c.state == "off"
    assert not c.active


def test_sentences_follow_the_house_style():
    texts = [
        curtail.START_REASON,
        curtail.END_REASON,
        curtail.BACK_REASON,
        curtail.ON_NOTE,
        curtail.WAITING_NOTE,
        curtail.TESTING_NOTE,
        curtail.FAILED_NOTE,
        curtail.STUCK_NOTE,
        curtail.HAND_NOTE,
    ]
    for text in texts:
        assert "!" not in text
        assert "—" not in text
        assert "please" not in text.lower()
        assert "export" not in text.lower() or "export limit" in text.lower()
