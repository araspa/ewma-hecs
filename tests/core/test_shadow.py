# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The test run: HECS's own decisions played against the days as really run."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import (
    CHARGE,
    EXPORT,
    HOLD,
    SELF_USE,
    Limits,
    Slot,
    step,
)
from custom_components.hecs.core.shadow import (
    KEEP_DAYS,
    MAX_GAP_S,
    MIN_HOURS,
    Shadow,
    ShadowDay,
    tally,
)

PERTH = timezone(timedelta(hours=8))
START = datetime(2026, 11, 1, tzinfo=PERTH)
SPEC = BatterySpec(capacity=10.0, max_charge=5.0, max_discharge=5.0)
LIMITS = Limits(allow_grid_charge=True)


def sun(hour: int) -> float:
    return max(0.0, 3.0 - abs(hour - 12) * 0.6)


def use(hour: int) -> float:
    return 1.5 if 17 <= hour <= 21 else 0.6


def price(hour: int) -> float:
    return 0.1 if hour < 6 else 0.5


def real_day(day: int, spec: BatterySpec = SPEC, soc: float = 50.0):
    """One day as a house in plain self-use really ran it: rows and prices."""
    energy = spec.capacity * soc / 100
    out = []
    for h in range(24):
        when = START + timedelta(days=day, hours=h)
        slot = Slot(when, 1.0, sun(h), use(h), price(h), 0.05)
        energy, grid_in, grid_out, _, _ = step(
            slot, 0.0, energy, SELF_USE, 0.0, spec, LIMITS
        )
        row = HourRow(
            ts=int(when.timestamp()),
            pv=sun(h),
            load=use(h),
            grid_in=grid_in,
            grid_out=grid_out,
            seconds=3600,
            soc=100 * energy / spec.capacity,
        )
        out.append((when, row, price(h)))
    return out


def run_day(shadow: Shadow, day: int, choose, *, start_soc: float = 50.0) -> None:
    """Feed a day: decisions every 5 minutes, then the finished hour."""
    rows = real_day(day, soc=start_soc)
    for i, (when, row, buy) in enumerate(rows):
        base = when.timestamp()
        for k in range(13):  # 00:00 .. 01:00 in five-minute steps
            action, kw = choose(when.hour)
            shadow.decide(base + k * 300, action, kw)
        soc = start_soc if i == 0 else rows[i - 1][1].soc
        shadow.hour(when.date().isoformat(), when, row, buy, 0.05, soc, SPEC, LIMITS)
        # The next hour's decisions start fresh from its own first tick.
        shadow.last_ts = None


def close(shadow: Shadow, day: int) -> ShadowDay | None:
    """The first hour of the next day closes the one before."""
    when = START + timedelta(days=day + 1)
    row = HourRow(ts=int(when.timestamp()), seconds=3600, soc=50.0)
    return shadow.hour(
        when.date().isoformat(), when, row, 0.1, 0.05, 50.0, SPEC, LIMITS
    )


def self_use(_hour: int) -> tuple[str, float]:
    return SELF_USE, 0.0


def test_following_the_house_costs_what_the_house_paid():
    shadow = Shadow()
    run_day(shadow, 0, self_use)
    done = close(shadow, 0)
    assert done is not None
    assert done.hours == 24
    assert done.hecs == pytest.approx(done.paid, abs=1e-3)
    assert done.saved == pytest.approx(0.0, abs=1e-3)


def test_cheap_night_charging_beats_plain_self_use():
    def cheap_nights(hour: int) -> tuple[str, float]:
        return (CHARGE, 2.0) if hour < 4 else (SELF_USE, 0.0)

    shadow = Shadow()
    run_day(shadow, 0, cheap_nights)
    done = close(shadow, 0)
    assert done is not None
    assert done.hecs < done.paid  # bought at 0.1, used instead of 0.5


def test_holding_all_day_costs_more():
    shadow = Shadow()
    run_day(shadow, 0, lambda _h: (HOLD, 0.0))
    done = close(shadow, 0)
    assert done is not None
    assert done.hecs > done.paid


def test_a_short_day_is_left_out():
    shadow = Shadow()
    rows = real_day(0)
    for i, (when, row, buy) in enumerate(rows[: MIN_HOURS - 1]):
        shadow.decide(when.timestamp(), SELF_USE, 0.0)
        shadow.decide(when.timestamp() + 300, SELF_USE, 0.0)
        soc = 50.0 if i == 0 else rows[i - 1][1].soc
        shadow.hour(when.date().isoformat(), when, row, buy, 0.05, soc, SPEC, LIMITS)
        shadow.last_ts = None
    assert close(shadow, 0) is None
    assert shadow.days == []


def test_no_level_at_midnight_means_no_day():
    shadow = Shadow()
    rows = real_day(0)
    for when, row, buy in rows:
        shadow.decide(when.timestamp(), SELF_USE, 0.0)
        shadow.decide(when.timestamp() + 300, SELF_USE, 0.0)
        shadow.hour(when.date().isoformat(), when, row, buy, 0.05, None, SPEC, LIMITS)
        shadow.last_ts = None
    assert close(shadow, 0) is None


def test_an_hour_without_decisions_breaks_the_day():
    shadow = Shadow()
    rows = real_day(0)
    for i, (when, row, buy) in enumerate(rows):
        if i != 12:
            shadow.decide(when.timestamp(), SELF_USE, 0.0)
            shadow.decide(when.timestamp() + 300, SELF_USE, 0.0)
        soc = 50.0 if i == 0 else rows[i - 1][1].soc
        shadow.hour(when.date().isoformat(), when, row, buy, 0.05, soc, SPEC, LIMITS)
        shadow.last_ts = None
    assert close(shadow, 0) is None


def test_a_long_gap_is_not_counted():
    shadow = Shadow()
    shadow.decide(0.0, SELF_USE, 0.0)
    shadow.decide(MAX_GAP_S + 1, CHARGE, 3.0)
    assert shadow.mix == {}
    shadow.decide(MAX_GAP_S + 61, CHARGE, 3.0)
    assert shadow.mix[CHARGE] == [60.0, 180.0]


def test_the_time_goes_to_the_decision_made_before_it():
    shadow = Shadow()
    shadow.decide(0.0, CHARGE, 3.0)
    shadow.decide(300.0, HOLD, 0.0)
    assert shadow.mix == {CHARGE: [300.0, 900.0]}


def test_a_short_day_still_follows_its_hours():
    shadow = Shadow()
    when, row, buy = real_day(0)[0]
    for k in range(12):  # 55 minutes measured, last order runs to the boundary
        shadow.decide(when.timestamp() + k * 300, SELF_USE, 0.0)
    shadow.hour(when.date().isoformat(), when, row, buy, 0.05, 50.0, SPEC, LIMITS)
    assert shadow.hours == 1
    assert shadow.energy is not None


def test_an_unknown_action_counts_as_self_use():
    shadow = Shadow()
    shadow.decide(0.0, "boost", 0.0)
    shadow.decide(30.0, "boost", 0.0)
    assert list(shadow.mix) == [SELF_USE]


def test_pause_breaks_the_day():
    shadow = Shadow()
    run_day(shadow, 0, self_use)
    shadow.pause()
    assert close(shadow, 0) is None


def test_mixed_hour_splits_by_time():
    shadow = Shadow()
    when = START
    row = HourRow(ts=int(when.timestamp()), load=1.0, grid_in=1.0, seconds=3600, soc=50)
    for k in range(13):  # a decision every five minutes
        shadow.decide(k * 300.0, HOLD if k < 6 else EXPORT, 0.0)
    # Six steps of hold (00:00-00:30), then six of export (00:30-01:00).
    assert shadow.mix[HOLD][0] == pytest.approx(1800.0)
    assert shadow.mix[EXPORT][0] == pytest.approx(1800.0)
    shadow.hour("2026-11-01", when, row, 0.3, 0.05, 50.0, SPEC, LIMITS)
    # Hold: 0.5 kWh from the grid. Export: the battery runs the house and sells.
    assert shadow.hecs < 0.5 * 0.3
    assert shadow.paid == pytest.approx(0.3)
    assert shadow.hours == 1


def test_energy_left_behind_is_credited():
    def charge_late(hour: int) -> tuple[str, float]:
        return (CHARGE, 5.0) if hour == 23 else (SELF_USE, 0.0)

    flat = Shadow()
    run_day(flat, 0, self_use)
    charged = Shadow()
    run_day(charged, 0, charge_late)
    a, b = close(flat, 0), close(charged, 0)
    assert a is not None
    assert b is not None
    # Charging at 0.5 and being credited at the day's cheapest (0.1) still costs.
    assert b.hecs > a.hecs
    # But not the full price of the energy bought: the stored part is credited.
    raw = charged.days[-1]
    assert raw.hecs < a.hecs + 5.0 * 0.5


def test_days_are_kept_and_replaced():
    shadow = Shadow()
    for d in range(KEEP_DAYS + 3):
        shadow.days.append(ShadowDay(f"d{d:03}", 1.0, 0.5, 24))
    run_day(shadow, 0, self_use)
    close(shadow, 0)
    assert len(shadow.days) == KEEP_DAYS
    assert shadow.days[-1].day == "2026-11-01"


def test_storage_round_trip():
    shadow = Shadow()
    run_day(shadow, 0, self_use)
    run_day(shadow, 1, self_use)
    assert shadow.hours == 24
    assert len(shadow.days) == 1
    back = Shadow.restore(shadow.dump())
    assert back.days == shadow.days
    assert back.day == shadow.day
    assert back.hours == shadow.hours
    assert back.energy == pytest.approx(shadow.energy, abs=1e-3)
    assert back.mix == {}
    assert back.last_ts is None
    assert close(back, 1) is not None


def test_old_results_are_kept_separate_and_open_calculations_do_not_resume():
    old = Shadow()
    run_day(old, 0, self_use)
    run_day(old, 1, self_use)
    data = old.dump()
    data.pop("comparison_version")
    data.pop("ended")
    restored = Shadow.restore(data)
    assert restored.days == []
    assert restored.day is None
    assert close(restored, 1) is None
    assert Shadow.restore(restored.dump()).legacy_days == old.days


def test_partial_new_day_is_not_resumed_after_restart():
    shadow = Shadow()
    when, row, buy = real_day(0)[0]
    for k in range(13):
        shadow.decide(when.timestamp() + k * 300, SELF_USE, 0)
    shadow.hour(when.date().isoformat(), when, row, buy, 0.05, 50.0, SPEC, LIMITS)
    assert shadow.hours == 1
    restored = Shadow.restore(shadow.dump())
    assert restored.day is None
    assert restored.energy is None
    assert restored.hours == 0


@pytest.mark.parametrize(
    "data",
    [None, [], "x", {"days": "x"}, {"days": [["d", "a", 1, 2]]}, {"day": 3}],
)
def test_damaged_storage_starts_afresh(data):
    back = Shadow.restore(data)
    assert back.day is None
    assert back.days == []


def test_damaged_day_records_are_dropped():
    good = ["2026-11-01", 2.0, 1.5, 24]
    assert ShadowDay.restore(good) == ShadowDay("2026-11-01", 2.0, 1.5, 24)
    for bad in (
        ["2026-11-01", True, 1.5, 24],
        ["2026-11-01", float("nan"), 1.5, 24],
        ["2026-11-01", 2, 1.5, 2],
        ["2026-11-01", 2.0, 1.5, 24.5],
        ["2026-11-01", 2.0, 1.5],
        [1, 2.0, 1.5, 24],
    ):
        assert ShadowDay.restore(bad) is None


def test_tally():
    days = [
        ShadowDay("a", 3.0, 2.0, 24),
        ShadowDay("b", 2.0, 2.5, 24),
        ShadowDay("c", 1.0, 1.0, 24),
    ]
    t = tally(days)
    assert (t.days, t.paid, t.hecs, t.hecs_cheaper) == (3, 6.0, 5.5, 1)
    assert t.saved == pytest.approx(0.5)


def test_no_full_day_from_five_minutes_per_hour():
    shadow = Shadow()
    for when, row, buy in real_day(0):
        shadow.decide(when.timestamp(), HOLD, 0.0)
        shadow.decide(when.timestamp() + 300, HOLD, 0.0)
        shadow.hour(when.date().isoformat(), when, row, buy, 0.05, 50.0, SPEC, LIMITS)
    assert close(shadow, 0) is None


def test_missing_hour_or_closing_level_cannot_be_scored():
    for skip in (0, 12, 23, None):
        shadow = Shadow()
        for when, row, buy in real_day(0):
            if when.hour == skip:
                continue
            if skip is None and when.hour == 23:
                row.soc = None
            for k in range(13):
                shadow.decide(when.timestamp() + k * 300, SELF_USE, 0.0)
            shadow.hour(
                when.date().isoformat(), when, row, buy, 0.05, 50.0, SPEC, LIMITS
            )
        assert close(shadow, 0) is None


def test_action_order_matters_when_the_battery_fills_between_decisions():
    shadow = Shadow()
    when = START
    row = HourRow(ts=int(when.timestamp()), seconds=3600, soc=100)
    # Already full. First charge cannot fit. After selling, the second can.
    spec = BatterySpec(10, 3, 3, round_trip=1.0)
    for k in range(13):
        action = EXPORT if 4 <= k < 8 else CHARGE
        shadow.decide(when.timestamp() + k * 300, action, 3.0)
    shadow.hour(
        "2026-11-01", when, row, 0.30, 0.05, 100.0, spec, Limits(allow_export=True)
    )
    assert shadow.energy == pytest.approx(10.0)
    assert shadow.hecs == pytest.approx(0.25)


def test_closing_credit_matches_cost_to_replace_stored_energy():
    shadow = Shadow()
    spec = BatterySpec(10, 5, 5, round_trip=0.81)
    for h in range(24):
        when = START + timedelta(hours=h)
        row = HourRow(ts=int(when.timestamp()), seconds=3600, soc=50.0)
        for k in range(13):
            shadow.decide(when.timestamp() + k * 300, CHARGE if h == 23 else HOLD, 1.0)
        shadow.hour("2026-11-01", when, row, 0.30, 0.05, 50.0, spec, LIMITS)
    # Buying 1 kWh for 30c stores 0.9 kWh. Replacing it costs 30c.
    next_day = START + timedelta(days=1)
    done = shadow.hour(
        "2026-11-02",
        next_day,
        HourRow(int(next_day.timestamp())),
        0.30,
        0.05,
        50.0,
        spec,
        LIMITS,
    )
    assert done is not None
    assert done.saved == pytest.approx(0.0)


@pytest.mark.parametrize("restart", [False, True])
def test_calibration_does_not_revalue_a_day_in_progress(restart):
    first = BatterySpec(10, 5, 5, round_trip=0.81)
    second = BatterySpec(8, 5, 5, round_trip=1.0)
    shadow = Shadow()
    for h in range(24):
        when = START + timedelta(hours=h)
        row = HourRow(ts=int(when.timestamp()), seconds=3600, soc=50)
        for k in range(13):
            shadow.decide(when.timestamp() + k * 300, CHARGE if h == 23 else HOLD, 1.0)
        shadow.hour(
            "2026-11-01", when, row, 0.3, 0.05, 50.0, first if h < 9 else second, LIMITS
        )
        shadow.last_ts = None
    assert shadow.real_end == pytest.approx(5.0)
    assert shadow.energy == pytest.approx(5.9)
    if restart:
        shadow = Shadow.restore(shadow.dump())
    when = START + timedelta(days=1)
    for k in range(13):
        shadow.decide(when.timestamp() + k * 300, HOLD, 0)
    done = shadow.hour(
        "2026-11-02",
        when,
        HourRow(int(when.timestamp()), seconds=3600, soc=50),
        0.3,
        0.05,
        50.0,
        second,
        LIMITS,
    )
    assert done is not None
    assert done.saved == pytest.approx(0)
    assert shadow.energy == pytest.approx(4)
    assert shadow.real_end == pytest.approx(4)


def test_pending_day_without_known_calibration_is_not_repriced_after_upgrade():
    shadow = Shadow()
    run_day(shadow, 0, self_use)
    run_day(shadow, 1, self_use)
    state = shadow.dump()
    state.pop("round_trip")
    old = Shadow.restore(state)
    assert old.days == shadow.days
    assert old.day is None
    assert close(old, 1) is None


def test_calibration_lock_does_not_freeze_power_limits():
    shadow = Shadow()
    for h in range(2):
        when = START + timedelta(hours=h)
        for k in range(13):
            shadow.decide(when.timestamp() + k * 300, CHARGE, 3.0)
        spec = SPEC if h == 0 else replace(SPEC, max_charge=0.0)
        shadow.hour(
            "2026-11-01",
            when,
            HourRow(int(when.timestamp()), seconds=3600, soc=50),
            0.3,
            0.05,
            50.0,
            spec,
            LIMITS,
        )
        shadow.last_ts = None
    assert shadow.hecs == pytest.approx(0.9)
