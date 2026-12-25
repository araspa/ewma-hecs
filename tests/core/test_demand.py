# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.hecs.core.demand import (
    GAP_S,
    HEADROOM_CAP,
    DemandSpec,
    DemandTracker,
    window_slots,
)

PERTH = timezone(timedelta(hours=8))
SPEC = DemandSpec(rate=0.5, start=15 * 60, end=21 * 60)


def at(day, hh, mm=0, ss=0, month=12):
    """Local Perth time. 1 Dec 2026 is a Tuesday."""
    return datetime(2026, month, day, hh, mm, ss, tzinfo=PERTH)


def push(tracker, local, kw):
    tracker.update(local.timestamp(), local, kw)


def feed(tracker, start, seconds, kw, step=30):
    """Readings every `step` seconds from start, for `seconds` (end excluded)."""
    for s in range(0, seconds, step):
        local = start + timedelta(seconds=s)
        push(tracker, local, kw(s) if callable(kw) else kw)


def full_block(tracker, start, kw):
    """One whole measured block, closed by a reading at the next block start."""
    feed(tracker, start, 1800, kw)
    push(tracker, start + timedelta(minutes=30), kw)


# The window


def test_window_on_inside_and_off_outside():
    assert SPEC.on(at(1, 15))
    assert SPEC.on(at(1, 20, 59))
    assert not SPEC.on(at(1, 21))
    assert not SPEC.on(at(1, 14, 59))


def test_window_wraps_midnight():
    spec = DemandSpec(rate=1, start=22 * 60, end=2 * 60)
    assert spec.on(at(1, 23))
    assert spec.on(at(2, 1, 59))
    assert not spec.on(at(2, 2))
    assert not spec.on(at(1, 12))


def test_window_equal_ends_is_all_day():
    spec = DemandSpec(rate=1, start=0, end=1440)
    assert spec.on(at(1, 0))
    assert spec.on(at(1, 23, 59))


def test_window_days_use_the_local_weekday():
    weekdays = DemandSpec(rate=1, start=900, end=1260, days="weekdays")
    weekends = DemandSpec(rate=1, start=900, end=1260, days="weekends")
    friday, saturday = at(4, 16), at(5, 16)
    assert weekdays.on(friday)
    assert not weekdays.on(saturday)
    assert weekends.on(saturday)
    assert not weekends.on(friday)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"days": "holidays"},
        {"block_min": 0},
        {"block_min": 7},
        {"start": -1},
        {"end": 1441},
    ],
)
def test_spec_refuses_what_cannot_be_measured(kwargs):
    base = {"rate": 1.0, "start": 900, "end": 1260}
    with pytest.raises(ValueError, match=r"."):
        DemandSpec(**(base | kwargs))


def test_window_slots_marks_each_slot_start():
    starts = [at(1, 14, 30), at(1, 15), at(1, 20, 30), at(1, 21)]
    assert window_slots(SPEC, starts) == [False, True, True, False]
    assert window_slots(SPEC, []) == []


# Measuring blocks


def test_a_full_block_sets_the_peak_once_it_finishes():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1800, 3.0)
    assert tracker.peak == 0.0
    push(tracker, at(1, 15, 30), 1.0)
    assert tracker.peak == pytest.approx(3.0)
    assert tracker.cost(31) == pytest.approx(0.5 * 3.0 * 31)
    assert tracker.extra(4.0, 31) == pytest.approx(0.5 * 1.0 * 31)  # noqa: S610
    assert tracker.extra(2.0, 31) == 0.0  # noqa: S610


def test_the_highest_block_wins_and_a_lower_one_is_free():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(1, 15), 3.0)
    full_block(tracker, at(1, 15, 30), 5.0)
    full_block(tracker, at(1, 16), 1.0)
    assert tracker.peak == pytest.approx(5.0)


def test_a_block_outside_or_across_the_window_edge_does_not_count():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(1, 14, 30), 9.0)
    full_block(tracker, at(1, 21), 9.0)
    assert tracker.peak == 0.0
    edge = DemandSpec(rate=1, start=15 * 60 + 10, end=21 * 60)
    tracker = DemandTracker(edge)
    full_block(tracker, at(1, 15), 9.0)
    assert tracker.peak == 0.0
    full_block(tracker, at(1, 15, 30), 4.0)
    assert tracker.peak == pytest.approx(4.0)


def test_a_weekend_block_does_not_count_on_a_weekday_plan():
    tracker = DemandTracker(DemandSpec(rate=1, start=900, end=1260, days="weekdays"))
    full_block(tracker, at(5, 15), 6.0)
    assert tracker.peak == 0.0
    assert tracker.headroom is None


def test_a_reading_straddling_the_block_edge_is_split():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15, 29, 50), 6.0)
    push(tracker, at(1, 15, 30, 10), 0.0)
    # 10 s of 6 kW belongs to the new block.
    assert tracker.block == pytest.approx(6.0 * 10 / 3600 / 0.5)


def test_measured_share_edge_ninety_percent():
    # Readings stop early: 27 minutes measured counts, a little less does not.
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 27 * 60 + 30, 4.0)
    push(tracker, at(1, 15, 30), 4.0)  # gap of 150 s is still measured
    assert tracker.peak > 0
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 26 * 60 + 30, 4.0)
    push(tracker, at(1, 15, 30), 4.0)  # gap of 210 s is not
    assert tracker.peak == 0.0


def test_gap_edge_just_inside_and_just_over():
    assert GAP_S == 180
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), 2.0)
    push(tracker, at(1, 15, 3), 2.0)
    assert tracker.block == pytest.approx(2.0 * 180 / 3600 / 0.5)
    push(tracker, at(1, 15, 6, 1), 2.0)
    # The 181 unread seconds add nothing and are left out: 1619 of 1800 are known.
    assert tracker.block == pytest.approx(2.0 * 180 / 1619)


def test_long_gaps_are_not_guessed():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1800, 6.0, step=240)
    push(tracker, at(1, 15, 30), 6.0)
    assert tracker.peak == 0.0


def test_unknown_readings_are_not_measured_time():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), 3.0)
    push(tracker, at(1, 15, 1), None)
    push(tracker, at(1, 15, 2), float("nan"))
    push(tracker, at(1, 15, 3), 3.0)
    # Only the first minute was measured: 3 kW for a minute, over 28 known minutes.
    assert tracker.block == pytest.approx(3.0 / 28)
    # The two unread minutes are unknown, not free: 3 kW read is 3 kW expected.
    assert tracker.projected == pytest.approx(3.0)


def test_negative_reading_counts_as_nothing_bought():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), -2.0)
    push(tracker, at(1, 15, 1), -2.0)
    assert tracker.block == 0.0


def test_time_going_backwards_adds_nothing():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15, 5), 3.0)
    push(tracker, at(1, 15, 4), 3.0)
    assert tracker.block == 0.0


def test_peak_resets_when_the_month_changes():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(30, 15, month=11), 5.0)
    assert tracker.peak == pytest.approx(5.0)
    push(tracker, at(1, 9), 0.0)
    assert tracker.peak == 0.0


def test_last_block_of_the_month_counts_for_that_month_only():
    spec = DemandSpec(rate=1, start=23 * 60, end=1440)
    tracker = DemandTracker(spec)
    full_block(tracker, at(30, 23, 30, month=11), 7.0)
    # It finished at midnight on 1 December, so December starts clean.
    assert tracker.peak == 0.0


# What may still be drawn


def test_before_any_reading():
    tracker = DemandTracker(SPEC)
    assert tracker.peak == 0.0
    assert tracker.block == 0.0
    assert tracker.projected == 0.0
    assert tracker.limit == 2.0
    assert tracker.headroom is None
    assert not tracker.guard


def test_headroom_formula_and_limit():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 15 * 60 + 30, 1.0)
    push(tracker, at(1, 15, 15), 1.0)
    # used 0.25 kWh, limit 2 kW over 0.5 h is 1 kWh, 0.25 h left.
    assert tracker.block == pytest.approx(0.5)
    assert tracker.projected == pytest.approx(1.0)
    assert tracker.headroom == pytest.approx(3.0)


def test_headroom_uses_the_peak_once_it_is_higher():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(1, 15), 4.0)
    assert tracker.limit == pytest.approx(4.0)
    # Just started the next block, 4 kW is allowed for the rest of it.
    assert tracker.headroom == pytest.approx(4.0)


def test_headroom_is_never_negative_and_is_capped():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1200, 5.0)
    assert tracker.headroom == 0.0
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1800, 0.0)
    push(tracker, at(1, 15, 29, 59), 0.0)
    assert tracker.headroom == HEADROOM_CAP
    # Nothing read before the last second: the aim is all that is known.
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15, 29, 59), 0.0)
    assert tracker.headroom == pytest.approx(2.0)


def test_headroom_is_none_outside_the_window():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 21, 5), 1.0)
    assert tracker.headroom is None


# The guard


def test_guard_needs_two_updates_over_then_two_well_under():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), 5.0)
    assert not tracker.guard
    push(tracker, at(1, 15, 0, 30), 5.0)
    assert tracker.guard
    push(tracker, at(1, 15, 1), 0.0)
    assert tracker.guard
    push(tracker, at(1, 15, 1, 30), 0.0)
    assert not tracker.guard


def test_guard_holds_in_the_band_between():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), 5.0)
    push(tracker, at(1, 15, 0, 30), 5.0)
    assert tracker.guard
    # projected just under the limit but above 90% of it
    push(tracker, at(1, 15, 1), 1.8)
    assert 0.9 * tracker.limit < tracker.projected <= tracker.limit
    assert tracker.guard
    push(tracker, at(1, 15, 1, 30), 1.8)
    assert 0.9 * tracker.limit < tracker.projected <= tracker.limit
    assert tracker.guard


def test_one_spike_alone_does_not_switch_it_on():
    tracker = DemandTracker(SPEC)
    push(tracker, at(1, 15), 5.0)
    push(tracker, at(1, 15, 0, 30), 0.0)
    push(tracker, at(1, 15, 1), 5.0)
    assert not tracker.guard


def test_guard_drops_when_the_block_ends():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1800, 9.0)
    assert tracker.guard
    push(tracker, at(1, 15, 30), 9.0)
    assert not tracker.guard


def test_guard_drops_when_the_window_closes():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 20, 30), 1800, 9.0)
    assert tracker.guard
    push(tracker, at(1, 21), 9.0)
    assert not tracker.guard
    push(tracker, at(1, 21, 0, 30), 9.0)
    assert not tracker.guard


# Restarts


def test_restart_mid_block_keeps_the_block_and_the_peak():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(1, 15), 3.0)
    feed(tracker, at(1, 15, 30), 600, 4.0)
    data = json.loads(json.dumps(tracker.dump()))
    fresh = DemandTracker(SPEC)
    fresh.load(data)
    assert fresh.peak == pytest.approx(3.0)
    feed(fresh, at(1, 15, 40, 30), 1170, 4.0)
    push(fresh, at(1, 16), 0.0)
    # 60 s were lost to the restart, still well over 90% measured, all of it at 4 kW.
    assert fresh.peak == pytest.approx(4.0)


def test_a_saved_block_from_another_start_is_dropped():
    tracker = DemandTracker(SPEC)
    feed(tracker, at(1, 15), 1500, 4.0)
    fresh = DemandTracker(SPEC)
    fresh.load(tracker.dump())
    push(fresh, at(1, 15, 30), 0.0)
    assert fresh.block == 0.0
    feed(fresh, at(1, 15, 30), 1800, 0.0)
    push(fresh, at(1, 16), 0.0)
    assert fresh.peak == 0.0


def test_a_saved_peak_from_last_month_is_dropped():
    tracker = DemandTracker(SPEC)
    full_block(tracker, at(30, 15, month=11), 5.0)
    fresh = DemandTracker(SPEC)
    fresh.load(tracker.dump())
    assert fresh.peak == pytest.approx(5.0)
    push(fresh, at(1, 15), 0.0)
    assert fresh.peak == 0.0


@pytest.mark.parametrize(
    "garbage",
    [
        None,
        [],
        "x",
        {},
        {"month": 5, "peak": 3.0},
        {"month": "December", "peak": 3.0},
        {"month": "2026-12", "peak": "lots"},
        {"month": "2026-12", "peak": float("nan")},
        {"month": "2026-12", "peak": -4.0},
        {"block": "x"},
        {"block": {"start": 5}},
        {"block": {"start": "not a time"}},
        {"block": {"start": "2026-12-01T15:00:00"}},
        {"block": {"start": "2026-12-01T15:00:00+08:00", "used": "x"}},
        {"block": {"start": "2026-12-01T15:00:00+08:00", "measured": 1e9}},
    ],
)
def test_load_survives_garbage(garbage):
    tracker = DemandTracker(SPEC)
    tracker.load(garbage)
    feed(tracker, at(1, 15), 60, 1.0)
    assert tracker.peak == 0.0
    assert 0.0 <= tracker.block < 1.0
    json.dumps(tracker.dump())


def test_dump_before_any_reading():
    assert DemandTracker(SPEC).dump() == {"peak": 0.0, "month": None}
