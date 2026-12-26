# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json

import pytest

from custom_components.hecs.core.raised import (
    RETRIES,
    RETRY_S,
    SETTLE_S,
    SLOW_RETRY_S,
    Raised,
)


def raised_at(current=70.0, wanted=90.0, ts=0.0):
    """A setting HECS has just raised and that now shows the raised value."""
    r = Raised()
    assert r.decide(ts, current=current, wanted=wanted) == wanted
    assert r.decide(ts + 30, current=wanted, wanted=wanted) is None
    return r


def test_raises_and_remembers_the_owners_value():
    r = Raised()
    assert r.decide(0, current=70, wanted=90) == 90
    assert r.held
    assert r.saved == 70


def test_only_ever_raises():
    r = Raised()
    assert r.decide(0, current=70, wanted=60) is None
    assert r.decide(10, current=70, wanted=70) is None
    assert r.decide(20, current=70, wanted=70.5) is None  # inside the tolerance
    assert not r.held
    assert r.saved is None
    assert r.decide(30, current=70, wanted=70.6) == 70.6


def test_unknown_current_writes_nothing():
    r = Raised()
    assert r.decide(0, current=None, wanted=90) is None
    assert not r.held
    assert r.decide(0, current=float("nan"), wanted=90) is None
    r = raised_at()
    assert r.decide(100, current=None, wanted=None) is None
    assert r.held


def test_nan_wanted_counts_as_wanting_nothing():
    r = Raised()
    assert r.decide(0, current=70, wanted=float("nan")) is None
    r = raised_at()
    assert r.decide(100, current=90, wanted=float("nan")) == 70


def test_a_write_that_sticks_writes_nothing_more():
    r = raised_at()
    for ts in range(60, 2000, 60):
        assert r.decide(ts, current=90, wanted=90) is None
    assert r.held


def test_puts_the_owners_value_back_and_checks_it_stuck():
    r = raised_at()
    assert r.decide(100, current=90, wanted=None) == 70
    assert r.held  # until the owner's value shows
    assert r.decide(130, current=70, wanted=None) is None
    assert not r.held
    assert r.saved is None


def test_put_back_when_already_there_just_stops_holding():
    r = raised_at()
    # Odd, but close enough to the owner's value: nothing to write.
    assert r.decide(100, current=70.4, wanted=None) is None
    assert not r.held


def test_a_new_wanted_while_held_is_written_at_once():
    r = raised_at()
    assert r.decide(100, current=90, wanted=95) == 95
    # The old value still shows for a while: not a change by hand.
    for ts in range(130, 400, 30):
        out = r.decide(ts, current=90, wanted=95)
        assert out in (None, 95)
    assert r.held
    assert r.decide(400, current=95, wanted=95) is None


def test_a_lower_wanted_still_above_the_owners_value_is_written():
    r = raised_at()
    assert r.decide(100, current=90, wanted=80) == 80
    assert r.decide(130, current=80, wanted=80) is None
    assert r.held


def test_a_wanted_close_to_current_while_held_is_not_written():
    r = raised_at()
    assert r.decide(100, current=90, wanted=90.4) is None
    assert r.held


def test_a_wanted_at_or_below_the_owners_value_puts_it_back():
    r = raised_at()
    assert r.decide(100, current=90, wanted=70) == 70
    assert r.decide(130, current=70, wanted=70) is None
    assert not r.held
    # and it does not raise again from there
    assert r.decide(160, current=70, wanted=70) is None


def test_a_change_by_hand_wins_after_it_settles():
    r = raised_at()
    assert r.decide(100, current=85, wanted=90) is None
    assert r.held
    assert r.decide(100 + SETTLE_S - 1, current=85, wanted=90) is None
    assert r.held  # not yet a minute
    assert r.decide(100 + SETTLE_S, current=85, wanted=90) is None
    assert not r.held
    assert r.saved is None
    assert r.hands_off
    # It does not raise again until HECS has wanted nothing once.
    assert r.decide(300, current=85, wanted=90) is None
    assert r.decide(400, current=85, wanted=None) is None
    assert not r.hands_off
    assert r.decide(500, current=85, wanted=90) == 90
    assert r.saved == 85


def test_a_passing_odd_reading_is_forgotten():
    r = raised_at()
    assert r.decide(100, current=85, wanted=90) is None
    assert r.decide(130, current=90, wanted=90) is None
    assert r.decide(170, current=85, wanted=90) is None
    assert r.decide(200, current=85, wanted=90) is None
    assert r.held  # the odd run started again at 170
    assert r.decide(230, current=85, wanted=90) is None
    assert not r.held


def test_a_change_by_hand_while_putting_back_ends_without_hands_off():
    r = raised_at()
    assert r.decide(100, current=90, wanted=None) == 70
    assert r.decide(130, current=60, wanted=None) is None
    assert r.decide(130 + SETTLE_S, current=60, wanted=None) is None
    assert not r.held
    assert not r.hands_off


def test_a_write_that_did_not_stick_is_tried_three_more_times():
    r = Raised()
    assert r.decide(0, current=70, wanted=90) == 90
    assert r.decide(RETRY_S - 1, current=70, wanted=90) is None
    writes = [
        ts
        for ts in range(int(RETRY_S), 3000, 30)
        if r.decide(ts, current=70, wanted=90) == 90
    ]
    assert writes == [120, 240, 360]
    assert len(writes) == RETRIES
    assert r.held  # still holds the owner's value
    assert r.saved == 70
    # A new wanted starts again.
    assert r.decide(3000, current=70, wanted=95) == 95
    # Wanting nothing finds the owner's value already showing. The raise can still
    # show late, so the owner's value is remembered for another hour.
    assert r.decide(3030, current=70, wanted=None) is None
    assert r.held
    assert r.decide(3030 + SLOW_RETRY_S, current=70, wanted=None) is None
    assert not r.held


def test_giving_up_ends_when_wanted_changes_and_comes_back():
    r = Raised()
    r.decide(0, current=70, wanted=90)
    for ts in range(120, 600, 120):
        r.decide(ts, current=70, wanted=90)
    assert r.decide(700, current=70, wanted=90) is None
    assert r.decide(710, current=70, wanted=90.2) is None  # within tolerance
    assert r.decide(720, current=70, wanted=91) == 91


def test_a_put_back_that_did_not_stick_is_tried_again():
    r = raised_at()
    assert r.decide(100, current=90, wanted=None) == 70
    writes = [
        ts for ts in range(130, 2000, 10) if r.decide(ts, current=90, wanted=None) == 70
    ]
    assert writes == [220, 340, 460]
    assert r.held
    assert r.decide(3000, current=70, wanted=None) is None
    assert not r.held


def test_wanting_more_again_while_putting_back():
    r = raised_at()
    assert r.decide(100, current=90, wanted=None) == 70
    # The put back has not shown yet and HECS wants the raise again.
    assert r.decide(110, current=90, wanted=90) is None
    assert r.held
    assert not r.restoring
    assert r.decide(140, current=90, wanted=90) is None
    # The put back did show before HECS wanted more: raise again.
    assert r.decide(150, current=90, wanted=None) == 70
    assert r.decide(160, current=70, wanted=95) == 95


def test_a_new_wanted_that_already_shows_is_adopted():
    r = raised_at()
    assert r.decide(100, current=95, wanted=95) is None
    assert r.written == 95
    assert r.before == 90
    assert r.decide(130, current=95, wanted=None) == 70


def test_restart_in_the_middle_still_puts_the_value_back():
    r = raised_at()
    data = json.loads(json.dumps(r.dump()))
    assert data == {
        "saved": 70.0,
        "written": 90.0,
        "before": None,
        "shown": None,
        "confirmed": True,
        "hands_off": False,
    }
    again = Raised()
    again.load(data)
    assert again.held
    assert again.decide(1000, current=90, wanted=None) == 70


def test_restart_with_a_write_in_flight_is_not_a_change_by_hand():
    r = raised_at()
    assert r.decide(100, current=90, wanted=95) == 95
    again = Raised()
    again.load(r.dump())
    assert again.decide(110, current=90, wanted=95) == 95  # timers start fresh
    for ts in range(140, 400, 30):
        again.decide(ts, current=90, wanted=95)
    assert again.held


def test_hands_off_survives_a_restart():
    r = raised_at()
    r.decide(100, current=85, wanted=90)
    r.decide(200, current=85, wanted=90)
    again = Raised()
    again.load(r.dump())
    assert again.hands_off
    assert again.decide(300, current=85, wanted=90) is None


def test_hands_off_loaded_while_held_still_puts_back():
    r = Raised()
    r.load({"saved": 70, "written": 90, "hands_off": True})
    assert r.decide(0, current=90, wanted=None) == 70
    assert r.decide(30, current=70, wanted=None) is None
    assert not r.held


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "x",
        {},
        {"saved": "x", "written": 90},
        {"saved": float("nan"), "written": 90},
        {"saved": float("inf")},
        {"saved": True, "hands_off": "yes"},
        {"hands_off": 1},
    ],
)
def test_load_ignores_garbage(data):
    r = Raised()
    r.load(data)
    assert not r.held
    assert r.written is None
    assert not r.hands_off
    assert r.decide(0, current=70, wanted=90) == 90


def test_load_keeps_the_saved_value_when_the_rest_is_damaged():
    r = Raised()
    r.load({"saved": 70, "written": "bad", "before": float("nan")})
    assert r.held
    assert r.written is None
    assert r.before is None
    assert r.decide(0, current=90, wanted=None) is None  # 90 is not ours: wait
    assert r.decide(0, current=75, wanted=None) is None
    assert r.decide(30, current=70.2, wanted=None) is None
    assert not r.held


def test_a_bad_tolerance_falls_back_safely():
    r = Raised()
    assert r.decide(0, current=70, wanted=70.1, tolerance=-1) == 70.1
    r = Raised()
    assert r.decide(0, current=70, wanted=70.4, tolerance=float("nan")) is None


def test_putting_back_is_never_given_up():
    r = raised_at()
    sent = [
        ts
        for ts in range(100, 100 + 3 * 3600, 30)
        if r.decide(ts, current=90, wanted=None) is not None
    ]
    quick = [100 + RETRY_S * i for i in range(RETRIES + 1)]
    last = quick[-1]
    assert sent == [*quick, last + SLOW_RETRY_S, last + 2 * SLOW_RETRY_S]
    assert r.held
    assert r.saved == 70
    # the car wakes up and takes it
    assert r.decide(100 + 3 * 3600, current=70, wanted=None) is None
    assert not r.held


def test_a_raise_that_does_not_stick_is_still_left_alone():
    r = Raised()
    assert r.decide(0, current=70, wanted=90) == 90
    sent = [
        ts
        for ts in range(30, 3 * 3600, 30)
        if r.decide(ts, current=70, wanted=90) is not None
    ]
    assert len(sent) == RETRIES  # a sleeping car is not woken every hour for a raise
    assert r.held
    assert not r.hands_off


def test_a_device_that_rounds_the_value_is_not_a_change_by_hand():
    r = Raised()
    assert r.decide(0, current=80, wanted=92) == 92
    for ts in range(30, 900, 30):
        assert r.decide(ts, current=90, wanted=92) is None  # 92 became 90
    assert r.held
    assert r.saved == 80
    assert not r.hands_off
    assert r.shown == 90
    # and the owner's value still goes back afterwards
    assert r.decide(900, current=90, wanted=None) == 80
    assert r.decide(930, current=80, wanted=None) is None
    assert not r.held


def test_a_rounded_value_survives_a_restart():
    r = Raised()
    r.decide(0, current=80, wanted=92)
    r.decide(30, current=90, wanted=92)
    again = Raised()
    again.load(json.loads(json.dumps(r.dump())))
    for ts in range(1000, 1300, 30):
        assert again.decide(ts, current=90, wanted=92) is None
    assert again.held
    assert again.decide(1300, current=90, wanted=None) == 80


def test_a_change_by_hand_after_a_rounded_value_still_wins():
    r = Raised()
    r.decide(0, current=80, wanted=92)
    r.decide(30, current=90, wanted=92)
    assert r.decide(60, current=85, wanted=92) is None
    assert r.decide(60 + SETTLE_S, current=85, wanted=92) is None
    assert not r.held
    assert r.hands_off


def test_a_far_off_value_is_never_taken_for_rounding():
    r = Raised()
    r.decide(0, current=70, wanted=92)
    assert r.decide(30, current=80, wanted=92) is None  # 12 away: somebody's own
    assert r.decide(30 + SETTLE_S, current=80, wanted=92) is None
    assert not r.held
    assert r.hands_off


def test_the_owner_setting_their_value_back_is_a_change_by_hand():
    r = raised_at()
    sent = [
        ts
        for ts in range(300, 1200, 30)
        if r.decide(ts, current=70, wanted=90) is not None
    ]
    assert sent == []  # HECS never writes the raised value over it again
    assert not r.held
    assert r.hands_off


def test_a_raise_that_never_showed_is_written_again_not_dropped():
    r = Raised()
    assert r.decide(0, current=70, wanted=90) == 90
    assert r.decide(RETRY_S, current=70, wanted=90) == 90  # a lost write, not a hand
    assert r.held


def test_load_takes_a_huge_number_for_nothing():
    r = Raised()
    r.load({"saved": json.loads("1" + "0" * 400), "written": 90})
    assert not r.held
