# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from __future__ import annotations

import math
import re

from custom_components.hecs.core import selftest
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.core.selftest import (
    FAILED,
    PASSED,
    SKIPPED,
    UNCLEAR,
    Order,
    Reading,
    SelfTest,
)

ALL = (HOLD, CHARGE, EXPORT)


def at_rest(soc=50.0):
    """The house runs on the battery: 1.0 kW going out, nothing coming in."""
    return Reading(0.0, 1.0, soc)


def obedient(order, soc=50.0):
    """A battery that does what it is told."""
    if order is None or order.mode == SELF_USE:
        return at_rest(soc)
    if order.mode == HOLD:
        return Reading(0.0, 0.0, soc)
    if order.mode == CHARGE:
        return Reading(order.kw, 0.0, soc)
    return Reading(0.0, 1.0 + order.kw, soc)


def stubborn(order):
    """A battery that ignores every order."""
    return at_rest()


def begin(modes=ALL, reading=None, *, reserve=10.0, top=100.0, kw=1.0, ts=0.0):
    test = SelfTest()
    refusal = test.start(
        ts,
        modes,
        reading or at_rest(),
        reserve_soc=reserve,
        max_soc=top,
        test_kw=kw,
    )
    assert refusal is None
    return test


def drive(test, behave, *, start=0.0, every=10.0, limit=3000.0):
    """Tick until the test is over. The battery answers the last order sent."""
    log = []
    current = None
    ts = start
    while test.active and ts <= start + limit:
        order = test.tick(ts, behave(current))
        log.append((ts, order))
        if order is not None:
            current = order
        ts += every
    return log


def modes_sent(log):
    out = []
    for _, order in log:
        if order is not None and (not out or out[-1] != order.mode):
            out.append(order.mode)
    return out


def test_an_obedient_battery_passes_every_step():
    test = begin()
    log = drive(test, obedient)
    assert [r.result for r in test.results] == [PASSED, PASSED, PASSED]
    assert [r.mode for r in test.results] == [HOLD, CHARGE, EXPORT]
    assert modes_sent(log) == [
        SELF_USE,
        HOLD,
        SELF_USE,
        CHARGE,
        SELF_USE,
        EXPORT,
        SELF_USE,
    ]
    last_ts, last = log[-1]
    assert last == Order(SELF_USE, 0.0, "Test finished: the battery is back to normal")
    # each step ends 20 s after the first proof, well before its two minutes
    assert last_ts == 180
    assert test.finished_at == 180
    assert test.passed is True
    assert test.summary == "Passed: hold, charge and selling worked."
    assert not test.active
    assert test.tick(190, at_rest()) is None


def test_pass_notes_carry_the_numbers():
    test = begin()
    drive(test, obedient)
    notes = [r.note for r in test.results]
    assert notes == [
        "The battery held back when asked: it gave 0.0 kW, down from 1.0 kW.",
        "The battery charged at 1.0 kW when asked for 1.0 kW.",
        "The battery gave 2.0 kW when asked to sell at 1.0 kW, up from 1.0 kW.",
    ]


def test_orders_during_the_test_read_plainly():
    test = begin(kw=0.5)
    log = drive(test, obedient)
    reasons = {order.reason for _, order in log if order is not None}
    assert "Testing: watching the battery at rest before step 1 of 3" in reasons
    assert "Testing: asking the battery to hold" in reasons
    assert "Testing: asking the battery to charge at 0.5 kW" in reasons
    assert "Testing: asking the battery to sell at 0.5 kW" in reasons
    for _, order in log:
        if order is not None and order.mode in (SELF_USE, HOLD):
            assert order.kw == 0.0


def test_steps_always_run_hold_charge_sell_and_ignore_other_words():
    test = begin([EXPORT, "dance", HOLD])
    assert test.summary == "Testing: step 1 of 2"
    log = drive(test, obedient)
    assert [r.mode for r in test.results] == [HOLD, EXPORT]
    assert CHARGE not in modes_sent(log)


def test_refusals():
    test = SelfTest()
    common = {"reserve_soc": 10.0, "max_soc": 100.0}
    assert (
        test.start(0, ["dance"], at_rest(), **common)
        == "The inverter cannot be asked to hold, charge or sell, so there is nothing to test."
    )
    assert (
        test.start(0, ALL, Reading(0.0, 1.0, None), **common)
        == "The battery level is unknown, so the test cannot start."
    )
    assert (
        test.start(0, ALL, Reading(None, 1.0, 50.0), **common)
        == "The battery power is unknown, so the test cannot start."
    )
    assert (
        test.start(0, ALL, Reading(0.0, None, 50.0), **common)
        == "The battery power is unknown, so the test cannot start."
    )
    limits = "The battery limits are not set, so the test cannot start."
    assert test.start(0, ALL, at_rest(), reserve_soc=math.nan, max_soc=100) == limits
    assert test.start(0, ALL, at_rest(), reserve_soc=80, max_soc=20) == limits
    assert not test.active
    assert test.summary == "Not tested yet"
    assert test.passed is None
    assert test.finished_at is None
    assert test.tick(0, at_rest()) is None
    running = begin()
    assert running.start(5, ALL, at_rest(), **common) == "A test is already running."


def ask_kw(kw):
    test = begin([CHARGE], kw=kw)
    log = drive(test, obedient)
    return next(order.kw for _, order in log if order and order.mode == CHARGE)


def test_test_power_is_kept_small():
    assert ask_kw(5.0) == 1.0
    assert ask_kw(0.1) == 0.3
    assert ask_kw(0.6) == 0.6
    assert ask_kw(math.nan) == 0.3
    assert ask_kw(math.inf) == 0.3


def test_hold_cannot_be_judged_while_the_sun_runs_the_house():
    test = begin([HOLD], Reading(0.0, 0.3, 50.0))
    log = drive(test, lambda order: Reading(0.0, 0.39, 50.0))
    assert HOLD not in modes_sent(log)
    assert test.results[0].result == UNCLEAR
    assert test.results[0].note == (
        "The sun was running the house, so there was nothing to hold back. "
        "Try again after dark."
    )
    assert test.passed is None
    assert test.summary == "Could not be judged. Try again after dark."


def test_hold_is_judged_at_the_edge_of_enough_going_out():
    test = begin([HOLD])
    log = drive(
        test,
        lambda order: Reading(0.0, 0.0 if order and order.mode == HOLD else 0.4, 50.0),
    )
    assert HOLD in modes_sent(log)
    assert test.results[0].result == PASSED


def test_charge_cannot_be_judged_while_the_sun_charges():
    test = begin([CHARGE])
    drive(test, lambda order: Reading(0.2, 0.0, 50.0))
    assert test.results[0] == selftest.StepResult(
        CHARGE,
        UNCLEAR,
        "The sun was already charging the battery. Try again after dark.",
    )
    assert test.summary == "Could not be judged. Try again after dark."


def test_charge_is_skipped_near_full_and_sell_near_the_reserve():
    test = begin(ALL, at_rest(98.0), reserve=10.0, top=100.0)
    drive(test, lambda order: obedient(order, 98.0))
    assert [(r.mode, r.result) for r in test.results] == [
        (HOLD, PASSED),
        (CHARGE, SKIPPED),
        (EXPORT, PASSED),
    ]
    assert (
        test.results[1].note == "The battery is full, so charging could not be tested."
    )
    assert (
        test.summary == "Passed: hold and selling worked. Charge could not be judged."
    )
    test = begin([CHARGE], at_rest(97.9), top=100.0)
    drive(test, lambda order: obedient(order, 97.9))
    assert test.results[0].result == PASSED
    test = begin([EXPORT], at_rest(15.0), reserve=10.0)
    assert test.tick(0, at_rest(15.0)) == Order(
        SELF_USE, 0.0, "Test finished: the battery is back to normal"
    )
    assert test.results[0] == selftest.StepResult(
        EXPORT, SKIPPED, "The battery is too low to test selling."
    )
    assert test.summary == "Could not be judged."
    assert test.passed is None
    assert not test.active
    test = begin([EXPORT], at_rest(15.1), reserve=10.0)
    drive(test, lambda order: obedient(order, 15.1))
    assert test.results[0].result == PASSED


def test_skip_uses_the_latest_level_seen():
    test = begin([HOLD, CHARGE], at_rest(50.0))
    drive(test, lambda order: obedient(order, 99.0))
    assert test.results[1].result == SKIPPED


def charge_test():
    """Tick a charge-only test into its ask, which begins at 30 s."""
    test = begin([CHARGE])
    for ts in (0, 10, 20):
        assert test.tick(ts, at_rest()).mode == SELF_USE
    assert test.tick(30, at_rest()).mode == CHARGE
    return test


def test_a_step_without_proof_fails_after_two_minutes():
    test = charge_test()
    assert test.tick(149, at_rest()).mode == CHARGE
    order = test.tick(150, at_rest())
    assert order.reason == "Test finished: the battery is back to normal"
    assert test.results[0] == selftest.StepResult(
        CHARGE,
        FAILED,
        "Asked the battery to charge at 1.0 kW; the most it took was 0.0 kW.",
    )
    assert test.passed is False
    assert test.summary == "Failed: the battery did not charge when asked."


def test_proof_must_last_twenty_seconds():
    test = charge_test()
    assert test.tick(40, Reading(1.0, 0.0, 50)).mode == CHARGE
    assert test.tick(59, Reading(1.0, 0.0, 50)).mode == CHARGE
    assert test.tick(60, Reading(1.0, 0.0, 50)).mode == SELF_USE
    assert test.results[0].result == PASSED


def test_charge_proof_needs_half_the_asked_power():
    test = charge_test()
    for ts in range(40, 150, 10):
        test.tick(ts, Reading(0.49, 0.0, 50))
    test.tick(150, Reading(0.49, 0.0, 50))
    assert test.results[0].note == (
        "Asked the battery to charge at 1.0 kW; the most it took was 0.5 kW."
    )
    assert test.results[0].result == FAILED


def test_an_unknown_reading_breaks_a_proof_but_does_not_fail_it():
    test = charge_test()
    test.tick(40, Reading(1.0, 0.0, 50))
    assert test.tick(50, Reading(None, None, None)).mode == CHARGE
    test.tick(60, Reading(1.0, 0.0, 50))
    assert test.tick(79, Reading(1.0, 0.0, 50)).mode == CHARGE
    assert test.tick(80, Reading(1.0, 0.0, 50)).mode == SELF_USE
    assert test.results[0].result == PASSED


def test_a_dip_breaks_a_proof():
    test = charge_test()
    test.tick(40, Reading(1.0, 0.0, 50))
    test.tick(50, Reading(0.1, 0.0, 50))
    assert test.tick(60, Reading(1.0, 0.0, 50)).mode == CHARGE
    assert test.tick(80, Reading(1.0, 0.0, 50)).mode == SELF_USE


def test_no_reading_at_all_during_the_ask_is_unclear():
    test = charge_test()
    unknown = Reading(None, None, None)
    for ts in range(40, 160, 10):
        test.tick(ts, unknown)
    assert test.results[0] == selftest.StepResult(
        CHARGE, UNCLEAR, "The battery meter gave no reading during the test."
    )
    assert test.passed is None


def test_no_reading_at_all_during_the_rest_is_unclear():
    test = begin([HOLD])
    log = drive(test, lambda order: Reading(None, 1.0, None))
    assert HOLD not in modes_sent(log)
    assert test.results[0].note == "The battery meter gave no reading during the test."


def test_hold_failure_gives_the_least_it_gave():
    test = begin([HOLD])
    drive(
        test,
        lambda order: Reading(0.0, 0.8 if order and order.mode == HOLD else 1.0, 50),
    )
    assert test.results[0] == selftest.StepResult(
        HOLD, FAILED, "Asked the battery to hold; the least it gave was 0.8 kW."
    )
    assert test.summary == "Failed: the battery did not hold when asked."


def test_hold_proof_edge():
    test = begin([HOLD])
    drive(
        test,
        lambda order: Reading(0.0, 0.2 if order and order.mode == HOLD else 1.0, 50),
    )
    assert test.results[0].result == PASSED
    assert test.results[0].note == (
        "The battery held back when asked: it gave 0.2 kW, down from 1.0 kW."
    )


def test_sell_must_rise_above_what_the_house_already_drew():
    test = begin([EXPORT])
    drive(
        test,
        lambda order: Reading(0.0, 1.4 if order and order.mode == EXPORT else 1.0, 50),
    )
    assert test.results[0] == selftest.StepResult(
        EXPORT,
        FAILED,
        "Asked the battery to sell at 1.0 kW; the most it gave was 1.4 kW, against 1.0 kW before.",
    )


def test_sell_needs_a_visible_amount_even_from_nothing():
    test = begin([EXPORT], Reading(0.0, 0.0, 50), kw=0.3)
    drive(
        test,
        lambda order: Reading(0.0, 0.29 if order and order.mode == EXPORT else 0.0, 50),
    )
    assert test.results[0].result == FAILED
    test = begin([EXPORT], Reading(0.0, 0.0, 50), kw=0.3)
    drive(
        test,
        lambda order: Reading(0.0, 0.3 if order and order.mode == EXPORT else 0.0, 50),
    )
    assert test.results[0].result == PASSED


def test_many_failures_are_named_together():
    test = begin()
    drive(test, stubborn)
    assert [r.result for r in test.results] == [FAILED, FAILED, FAILED]
    assert (
        test.summary == "Failed: the battery did not hold, charge or sell when asked."
    )


def test_selling_stops_at_the_reserve():
    test = begin([EXPORT], at_rest(16.0), reserve=10.0)
    for ts in (0, 10, 20, 30):
        test.tick(ts, at_rest(16.0))
    assert test.tick(40, Reading(0.0, 1.2, 10.1)).mode == EXPORT
    order = test.tick(50, Reading(0.0, 1.2, 10.0))
    assert order.mode == SELF_USE
    assert test.results[0] == selftest.StepResult(
        EXPORT,
        UNCLEAR,
        "The battery fell to 10%, so selling was stopped before it could be judged.",
    )


def test_charging_stops_at_the_top():
    test = begin([CHARGE], at_rest(90.0), top=95.0)
    for ts in (0, 10, 20, 30):
        test.tick(ts, at_rest(90.0))
    assert test.tick(40, Reading(0.1, 0.0, 94.9)).mode == CHARGE
    test.tick(50, Reading(0.1, 0.0, 95.0))
    assert test.results[0] == selftest.StepResult(
        CHARGE,
        UNCLEAR,
        "The battery reached 95%, so charging was stopped before it could be judged.",
    )


def test_proof_on_the_last_tick_beats_the_limit():
    test = begin([CHARGE], at_rest(90.0), top=95.0)
    for ts in (0, 10, 20, 30):
        test.tick(ts, at_rest(90.0))
    test.tick(40, Reading(1.0, 0.0, 94.0))
    test.tick(60, Reading(1.0, 0.0, 95.0))
    assert test.results[0].result == PASSED


def test_the_whole_test_stays_inside_its_time_with_uneven_ticks():
    test = begin()
    log = drive(test, stubborn, every=25.0)
    assert [r.result for r in test.results] == [FAILED, FAILED, FAILED]
    assert log[-1][0] <= 3 * (30 + 120) + 25
    asks = [ts for ts, order in log if order and order.mode != SELF_USE]
    assert asks


def test_a_stalled_coordinator_does_not_rush_the_next_step():
    test = begin([HOLD, CHARGE])
    test.tick(0, at_rest())
    test.tick(10, at_rest())
    # the step ran out of time long ago; the charge step still gets its full rest
    assert test.tick(30, at_rest()).mode == HOLD
    assert test.tick(500, at_rest()).mode == SELF_USE
    assert test.results[0].result == FAILED
    assert test.tick(529, at_rest()).mode == SELF_USE
    assert test.tick(530, at_rest()).mode == CHARGE


def test_a_late_rest_still_leaves_time_to_ask():
    test = begin([CHARGE])
    test.tick(0, at_rest())
    assert test.tick(400, at_rest()).mode == CHARGE
    assert test.tick(489, at_rest()).mode == CHARGE
    assert test.tick(490, at_rest()).mode == SELF_USE
    assert test.results[0].result == FAILED


def test_cancel_puts_the_battery_back_once_and_keeps_results():
    test = begin([HOLD, CHARGE])
    log = drive(test, obedient, limit=70)
    assert test.results[0].result == PASSED
    assert log[-1][1].mode == SELF_USE
    test.cancel(80)
    assert test.active
    assert test.tick(85, at_rest()) == Order(
        SELF_USE, 0.0, "Test stopped: the battery is back to normal"
    )
    assert not test.active
    assert test.tick(95, at_rest()) is None
    assert test.results[1] == selftest.StepResult(
        CHARGE, UNCLEAR, "The test was stopped."
    )
    assert test.finished_at == 80
    assert test.passed is None
    assert test.summary == "The test was stopped."
    restored = SelfTest()
    restored.load(test.dump())
    assert restored.passed is None
    test.cancel(100)
    assert len(test.results) == 2


def test_running_state_reports_progress_and_no_verdict():
    test = begin()
    drive(test, obedient, limit=70)
    assert test.summary == "Testing: step 2 of 3"
    assert test.passed is None
    copy = test.results
    copy.clear()
    assert len(test.results) == 1


def test_a_new_test_forgets_the_last_one():
    test = begin([HOLD])
    drive(test, stubborn)
    assert test.passed is False
    assert test.start(500, [CHARGE], at_rest(), reserve_soc=10, max_soc=100) is None
    assert test.results == []
    assert test.finished_at is None
    drive(test, obedient, start=500)
    assert test.passed is True
    assert test.finished_at is not None


def test_a_restart_mid_test_stops_it_safely():
    test = begin()
    drive(test, obedient, limit=100)
    saved = test.dump()
    fresh = SelfTest()
    fresh.load(saved)
    assert fresh.active
    assert fresh.tick(200, obedient(Order(CHARGE, 1.0, ""))) == Order(
        SELF_USE, 0.0, "A restart stopped the test: the battery is back to normal"
    )
    assert fresh.tick(210, at_rest()) is None
    assert not fresh.active
    assert [(r.mode, r.result) for r in fresh.results] == [
        (HOLD, PASSED),
        (CHARGE, UNCLEAR),
    ]
    assert fresh.results[1].note == "A restart stopped the test."
    assert fresh.finished_at == 200
    assert fresh.passed is None
    assert fresh.summary == "A restart stopped the test."


def test_a_restart_after_cancel_still_sends_the_release():
    test = begin()
    drive(test, obedient, limit=40)
    test.cancel(45)
    fresh = SelfTest()
    fresh.load(test.dump())
    assert (
        fresh.tick(50, at_rest()).reason
        == "Test stopped: the battery is back to normal"
    )
    assert fresh.finished_at == 45


def test_a_restart_after_a_finished_test_keeps_the_verdict():
    test = begin()
    drive(test, obedient)
    fresh = SelfTest()
    fresh.load(test.dump())
    assert not fresh.active
    assert fresh.tick(1000, at_rest()) is None
    assert fresh.results == test.results
    assert fresh.passed is True
    assert fresh.finished_at == 180
    assert fresh.summary == test.summary


def test_load_survives_garbage():
    for junk in (None, [], "x", 3, {"results": "x"}, {"finished_at": math.nan}):
        test = SelfTest()
        test.load(junk)
        assert not test.active
        assert test.summary == "Not tested yet"
    test = SelfTest()
    test.load(
        {
            "results": [
                {"mode": "dance", "result": PASSED, "note": "x"},
                {"mode": HOLD, "result": "great", "note": "x"},
                {"mode": HOLD, "result": PASSED, "note": 5},
                5,
                {"mode": HOLD, "result": PASSED, "note": "It held."},
            ],
            "finished_at": "soon",
            "running": True,
            "step": "dance",
            "closing": "Do a dance",
        }
    )
    assert test.results == [selftest.StepResult(HOLD, PASSED, "It held.")]
    assert test.tick(0, at_rest()).reason == (
        "A restart stopped the test: the battery is back to normal"
    )
    test = SelfTest()
    test.load({"closing": "Do a dance", "finished_at": math.inf})
    assert not test.active
    assert test.finished_at is None


def test_dump_is_plain_data():
    test = begin()
    drive(test, obedient, limit=50)
    saved = test.dump()
    assert saved["running"] is True
    assert saved["step"] == HOLD
    assert saved["results"] == []
    assert saved["closing"] is None


BANNED = re.compile(r"!|—|->|\bSOC\b|\bPV\b|\bimport|\bexport|please", re.I)


def test_every_sentence_a_person_reads_is_plain():
    texts = [
        value
        for name, value in vars(selftest).items()
        if name.isupper() and isinstance(value, str) and " " in value
    ]
    for behave in (obedient, stubborn):
        test = begin()
        log = drive(test, behave)
        texts += [order.reason for _, order in log if order is not None]
        texts += [r.note for r in test.results]
        texts.append(test.summary)
    assert len(texts) > 15
    for text in texts:
        assert not BANNED.search(text), text
