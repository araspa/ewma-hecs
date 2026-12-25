# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
from datetime import UTC, datetime, time, timedelta, timezone

import pytest

from custom_components.hecs.core.carcare import (
    BLIND_S,
    EVERY_S,
    KEEP,
    STUCK_S,
    DepartLearner,
    SocCarry,
    TimerWriter,
)

PACK = 60.0


def charge(carry, start, end, soc, kw=7.0, step=60, **kw_args):
    """Feed the carrier one call a minute and return the last answer."""
    out = None
    for ts in range(start, end + 1, step):
        out = carry.update(ts, soc=soc, kw=kw, charging=True, pack_kwh=PACK, **kw_args)
    return out


# SocCarry


def test_nothing_known_at_the_start():
    carry = SocCarry()
    assert carry.update(0, soc=None, kw=7, charging=True, pack_kwh=PACK) is None
    assert not carry.carried


def test_a_fresh_reading_is_used_as_it_is():
    carry = SocCarry()
    assert carry.update(0, soc=50, kw=0, charging=False, pack_kwh=PACK) == 50
    assert carry.update(60, soc=51, kw=0, charging=False, pack_kwh=PACK) == 51
    assert not carry.carried


def test_a_stuck_reading_is_carried_on_from_the_energy_put_in():
    carry = SocCarry()
    # 7 kW for 14 minutes would add 2.45 points, but it is not stuck long enough.
    assert charge(carry, 0, 840, 50) == 50
    assert not carry.carried
    # At 15 minutes: 1.75 kWh * 0.9 / 60 kWh = 2.625 points.
    assert charge(carry, int(STUCK_S), int(STUCK_S), 50) == pytest.approx(52.625)
    assert carry.carried


def test_too_little_energy_is_not_carried():
    carry = SocCarry()
    assert charge(carry, 0, 1800, 50, kw=1.0) == 50  # 0.75 points in half an hour
    assert not carry.carried


def test_a_carried_level_is_capped():
    carry = SocCarry()
    assert charge(carry, 0, 7200, 95) == 100
    carry = SocCarry()
    assert charge(carry, 0, 7200, 20, kw=50.0) == 60  # never more than 40 points
    assert carry.carried


def test_a_new_reading_is_trusted_again():
    carry = SocCarry()
    charge(carry, 0, 1800, 50)
    assert carry.carried
    assert carry.update(1860, soc=53, kw=7, charging=True, pack_kwh=PACK) == 53
    assert not carry.carried
    assert carry.kwh == 0
    # A lower reading is a change too, and is believed.
    assert carry.update(1920, soc=52, kw=7, charging=True, pack_kwh=PACK) == 52


def test_a_long_gap_adds_no_energy():
    carry = SocCarry()
    carry.update(0, soc=50, kw=7, charging=True, pack_kwh=PACK)
    carry.update(181, soc=50, kw=7, charging=True, pack_kwh=PACK)
    assert carry.kwh == 0
    carry.update(361, soc=50, kw=7, charging=True, pack_kwh=PACK)
    assert carry.kwh == pytest.approx(7 * 180 / 3600)


def test_energy_counts_only_while_charging_with_a_known_power():
    carry = SocCarry()
    carry.update(0, soc=50, kw=7, charging=False, pack_kwh=PACK)
    carry.update(60, soc=50, kw=None, charging=True, pack_kwh=PACK)
    carry.update(120, soc=50, kw=-3, charging=True, pack_kwh=PACK)
    carry.update(180, soc=50, kw=float("nan"), charging=True, pack_kwh=PACK)
    carry.update(240, soc=50, kw=7, charging=True, pack_kwh=PACK)
    assert carry.kwh == 0
    # The power seen counts for the time until the next call.
    carry.update(300, soc=50, kw=0, charging=False, pack_kwh=PACK)
    assert carry.kwh == pytest.approx(7 * 60 / 3600)


def test_a_missing_reading_is_carried_on_for_half_a_day():
    carry = SocCarry()
    carry.update(0, soc=50, kw=7, charging=True, pack_kwh=PACK)
    out = carry.update(60, soc=None, kw=7, charging=True, pack_kwh=PACK)
    assert out == pytest.approx(50 + 7 / 60 * 0.9 / PACK * 100)
    assert carry.carried
    last = carry.update(BLIND_S, soc=None, kw=0, charging=False, pack_kwh=PACK)
    assert last is not None
    assert (
        carry.update(BLIND_S + 1, soc=None, kw=0, charging=False, pack_kwh=PACK) is None
    )
    assert not carry.carried


def test_bad_pack_size_carries_nothing():
    carry = SocCarry()
    out = None
    for ts in range(0, 1801, 60):
        out = carry.update(ts, soc=50, kw=7, charging=True, pack_kwh=0)
    assert out == 50
    assert not carry.carried
    assert carry.update(1860, soc=None, kw=7, charging=True, pack_kwh=0) is None
    assert carry.update(1920, soc=50, kw=7, charging=True, pack_kwh=float("nan")) == 50
    assert not carry.carried


def test_a_nonsense_reading_is_not_used_or_kept():
    carry = SocCarry()
    charge(carry, 0, 1800, 50)
    assert carry.update(1860, soc=150, kw=7, charging=True, pack_kwh=PACK) is None
    assert carry.update(1920, soc=-1, kw=7, charging=True, pack_kwh=PACK) is None
    assert not carry.carried
    assert carry.last == 50
    # The energy kept counting, so the next stuck call carries on.
    assert carry.update(1980, soc=50, kw=7, charging=True, pack_kwh=PACK) > 50


def test_bad_efficiency_lifts_nothing():
    carry = SocCarry()
    assert charge(carry, 0, 1800, 50, efficiency=float("nan")) == 50
    assert not carry.carried
    carry = SocCarry()
    assert charge(carry, 0, 1800, 50, efficiency=5.0) == pytest.approx(
        50 + 7 * 0.5 / PACK * 100
    )


def test_soc_carry_survives_a_restart():
    carry = SocCarry()
    charge(carry, 0, 1200, 50)
    data = json.loads(json.dumps(carry.dump()))
    again = SocCarry()
    again.load(data)
    assert again.kwh == pytest.approx(carry.kwh)
    # The first call after a restart adds nothing: the gap is unknown.
    out = again.update(1260, soc=50, kw=7, charging=True, pack_kwh=PACK)
    assert out == pytest.approx(50 + carry.kwh * 0.9 / PACK * 100)
    assert again.carried


@pytest.mark.parametrize(
    "data",
    [None, [], "x", {}, {"last": "x"}, {"last": 150}, {"last": float("nan")}],
)
def test_soc_carry_load_ignores_garbage(data):
    carry = SocCarry()
    carry.load(data)
    assert carry.last is None
    assert carry.update(0, soc=None, kw=7, charging=True, pack_kwh=PACK) is None


def test_soc_carry_load_repairs_damaged_numbers():
    carry = SocCarry()
    carry.load({"last": 50, "changed_at": "x", "seen_at": None, "kwh": -4})
    assert carry.last == 50
    assert carry.kwh == 0
    assert carry.changed_at == 0


# DepartLearner

MONDAYS = [datetime(2026, 12, 21) + timedelta(weeks=n) for n in range(12)]


def leave(learner, day, hh, mm, home_for=timedelta(hours=10)):
    at = day.replace(hour=hh, minute=mm)
    learner.update(at - home_for, True)
    learner.update(at, False)


def test_usual_needs_three_leavings():
    learner = DepartLearner()
    leave(learner, MONDAYS[0], 7, 32)
    leave(learner, MONDAYS[1], 7, 10)
    assert learner.usual(0) is None
    assert learner.samples(0) == 2
    leave(learner, MONDAYS[2], 8, 0)
    assert learner.samples(0) == 3
    # Second earliest 07:32, less 15 minutes, rounded down to 07:15.
    assert learner.usual(0) == time(7, 15)
    assert learner.usual(1) is None
    assert learner.samples(1) == 0


def test_usual_is_fifteen_minutes_before_a_leaving_near_four():
    learner = DepartLearner()
    for day, minute in zip(MONDAYS, (5, 10, 20), strict=False):
        leave(learner, day, 4, minute)
    # Second earliest 04:10, less 15 minutes.
    assert learner.usual(0) == time(3, 55)


def test_a_short_stay_is_not_a_leaving():
    learner = DepartLearner()
    leave(learner, MONDAYS[0], 7, 0, home_for=timedelta(minutes=29))
    assert learner.samples(0) == 0
    leave(learner, MONDAYS[1], 7, 0, home_for=timedelta(minutes=30))
    assert learner.samples(0) == 1


@pytest.mark.parametrize(
    ("hh", "mm", "kept"),
    [(3, 59, 0), (4, 0, 1), (13, 59, 1), (14, 0, 0)],
)
def test_only_leavings_between_four_and_two_count(hh, mm, kept):
    learner = DepartLearner()
    leave(learner, MONDAYS[0], hh, mm)
    assert learner.samples(0) == kept


def test_only_the_first_leaving_of_a_day_counts():
    learner = DepartLearner()
    leave(learner, MONDAYS[0], 7, 0)
    leave(learner, MONDAYS[0], 9, 0, home_for=timedelta(hours=1))
    assert learner.days[0] == [7 * 60]
    leave(learner, MONDAYS[1], 8, 0)
    assert learner.days[0] == [7 * 60, 8 * 60]


def test_a_quick_stop_before_the_window_does_not_use_up_the_day():
    learner = DepartLearner()
    leave(learner, MONDAYS[0], 3, 0)  # too early
    leave(learner, MONDAYS[0], 7, 0, home_for=timedelta(hours=2))
    assert learner.days[0] == [7 * 60]


def test_home_time_counts_from_the_first_tick_home():
    learner = DepartLearner()
    at = MONDAYS[0].replace(hour=7)
    for minutes in (40, 20, 5):
        learner.update(at - timedelta(minutes=minutes), True)
    learner.update(at, False)
    assert learner.samples(0) == 1


def test_unknown_is_ignored():
    learner = DepartLearner()
    at = MONDAYS[0].replace(hour=7)
    learner.update(at - timedelta(hours=8), True)
    learner.update(at - timedelta(hours=1), None)
    learner.update(at, False)
    assert learner.samples(0) == 1


def test_the_first_sighting_away_is_not_a_leaving():
    learner = DepartLearner()
    learner.update(MONDAYS[0].replace(hour=7), False)
    learner.update(MONDAYS[0].replace(hour=7, minute=5), False)
    assert learner.samples(0) == 0


def test_keeps_the_last_eight_of_each_weekday():
    learner = DepartLearner()
    for n, day in enumerate(MONDAYS[:10]):
        leave(learner, day, 6, n)
    assert learner.samples(0) == KEEP
    assert learner.days[0] == [6 * 60 + n for n in range(2, 10)]


def test_depart_learner_survives_a_restart():
    learner = DepartLearner()
    for day in MONDAYS[:3]:
        leave(learner, day, 7, 30)
    data = json.loads(json.dumps(learner.dump()))
    again = DepartLearner()
    again.load(data)
    assert again.usual(0) == time(7, 15)
    # The day already counted is remembered, so it is not counted twice.
    leave(again, MONDAYS[2], 9, 0)
    assert again.samples(0) == 3


@pytest.mark.parametrize(
    "data",
    [None, [], {"days": "x"}, {"days": {"0": "x"}}, {"counted": 5}, {"counted": "x"}],
)
def test_depart_learner_load_ignores_garbage(data):
    learner = DepartLearner()
    learner.load(data)
    assert learner.samples(0) == 0
    assert learner.counted is None


def test_depart_learner_load_keeps_only_sound_times():
    learner = DepartLearner()
    learner.load(
        {
            "days": {
                "9": [400],
                "x": [400],
                "1": [400.5, "a", 100, 1500, 500, True],
                "2": [],
                "3": list(range(300, 320)),
            },
            "counted": "2026-12-21",
        }
    )
    assert learner.days == {1: [500], 3: list(range(312, 320))}
    assert learner.counted == datetime(2026, 12, 21).date()


# TimerWriter

PERTH = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 20, 18, 0, tzinfo=PERTH)


def window(start_h, start_m, end_h, end_m, day=21, tz=PERTH):
    return (
        datetime(2026, 12, day, start_h, start_m, tzinfo=tz),
        datetime(2026, 12, day, end_h, end_m, tzinfo=tz),
    )


def test_writes_the_window_rounded_outwards():
    writer = TimerWriter()
    out = writer.decide(0, window=window(1, 3, 5, 58), now=NOW, current=(None, None))
    assert out == (time(1, 0), time(6, 0))
    assert out[0].tzinfo is None


def test_an_exact_window_is_not_moved():
    writer = TimerWriter()
    out = writer.decide(0, window=window(1, 0, 5, 0), now=NOW, current=(None, None))
    assert out == (time(1, 0), time(5, 0))


def test_nothing_to_charge_writes_nothing():
    writer = TimerWriter()
    assert writer.decide(0, window=None, now=NOW, current=(time(1), time(5))) is None


def test_a_window_shorter_than_ten_minutes_is_ignored():
    writer = TimerWriter()
    assert (
        writer.decide(0, window=window(1, 0, 1, 9), now=NOW, current=(None, None))
        is None
    )
    assert writer.decide(
        0, window=window(1, 0, 1, 10), now=NOW, current=(None, None)
    ) == (
        time(1, 0),
        time(1, 10),
    )


def test_a_window_of_a_day_or_more_is_ignored():
    writer = TimerWriter()
    start = datetime(2026, 12, 21, 1, 0, tzinfo=PERTH)
    long = (start, start + timedelta(days=1))
    assert writer.decide(0, window=long, now=NOW, current=(None, None)) is None


@pytest.mark.parametrize(
    ("current", "written"),
    [
        ((time(1, 5), time(5, 55)), False),
        ((time(0, 51), time(6, 9)), False),
        ((time(1, 10), time(6, 0)), True),
        ((time(1, 0), time(5, 50)), True),
        ((None, time(6, 0)), True),
        ((time(1, 0), None), True),
    ],
)
def test_writes_only_a_real_change(current, written):
    writer = TimerWriter()
    out = writer.decide(0, window=window(1, 0, 6, 0), now=NOW, current=current)
    assert (out is not None) == written


def test_times_either_side_of_midnight_are_close():
    writer = TimerWriter()
    late = window(23, 55, 2, 0)
    late = (late[0] - timedelta(days=1), late[1])
    assert (
        writer.decide(0, window=late, now=NOW, current=(time(0, 2), time(2, 0))) is None
    )


def test_writes_at_most_every_half_hour():
    writer = TimerWriter()
    assert writer.decide(0, window=window(1, 0, 5, 0), now=NOW, current=(None, None))
    moved = window(2, 0, 5, 0)
    assert (
        writer.decide(EVERY_S - 1, window=moved, now=NOW, current=(time(1), time(5)))
        is None
    )
    assert writer.decide(
        EVERY_S, window=moved, now=NOW, current=(time(1), time(5))
    ) == (
        time(2),
        time(5),
    )


@pytest.mark.parametrize(
    ("now", "written"),
    [
        (datetime(2026, 12, 21, 0, 29, tzinfo=PERTH), True),
        (datetime(2026, 12, 21, 0, 30, tzinfo=PERTH), False),
        (datetime(2026, 12, 21, 3, 0, tzinfo=PERTH), False),
        (datetime(2026, 12, 21, 6, 0, tzinfo=PERTH), False),
    ],
)
def test_never_written_close_to_or_inside_the_window(now, written):
    writer = TimerWriter()
    out = writer.decide(0, window=window(1, 3, 5, 58), now=now, current=(None, None))
    assert (out is not None) == written


def test_the_window_is_written_on_the_local_clock():
    writer = TimerWriter()
    utc = window(17, 0, 21, 0, day=20, tz=UTC)  # 01:00 to 05:00 in Perth
    assert writer.decide(0, window=utc, now=NOW, current=(None, None)) == (
        time(1, 0),
        time(5, 0),
    )


def test_mixed_clocks_write_nothing():
    writer = TimerWriter()
    naive = tuple(moment.replace(tzinfo=None) for moment in window(1, 0, 5, 0))
    assert writer.decide(0, window=naive, now=NOW, current=(None, None)) is None
    plain_now = NOW.replace(tzinfo=None)
    assert writer.decide(0, window=naive, now=plain_now, current=(None, None)) == (
        time(1, 0),
        time(5, 0),
    )


def test_timer_writer_survives_a_restart():
    writer = TimerWriter()
    assert json.loads(json.dumps(writer.dump())) == {"sent_at": None}
    writer.decide(100, window=window(1, 0, 5, 0), now=NOW, current=(None, None))
    again = TimerWriter()
    again.load(json.loads(json.dumps(writer.dump())))
    moved = window(2, 0, 5, 0)
    assert again.decide(200, window=moved, now=NOW, current=(time(1), time(5))) is None


@pytest.mark.parametrize("data", [None, [], {}, {"sent_at": "x"}, {"sent_at": None}])
def test_timer_writer_load_ignores_garbage(data):
    writer = TimerWriter()
    writer.load(data)
    assert writer.decide(0, window=window(1, 0, 5, 0), now=NOW, current=(None, None))
