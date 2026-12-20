# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
from datetime import date, timedelta

import pytest

from custom_components.hecs.core import pool as pm
from custom_components.hecs.core.pool import PoolNeed, factor

TODAY = date(2026, 12, 20)
YESTERDAY = TODAY - timedelta(days=1)


def run(need, start, seconds, temp, day=TODAY, step=30, running=True):
    """Feed steady readings every `step` seconds, both ends included."""
    for ts in range(start, start + seconds + 1, step):
        need.read(float(ts), day, temp, running=running)


def settled(temp, day=TODAY, start=0):
    need = PoolNeed()
    run(need, start, 300, temp, day)
    return need


@pytest.mark.parametrize(
    ("temp", "want"),
    [
        (-5.0, 0.5),
        (10.0, 0.5),
        (13.0, 0.625),
        (16.0, 0.75),
        (20.0, 0.875),
        (24.0, 1.0),
        (25.5, 1.25),
        (27.0, 1.5),
        (28.5, 1.75),
        (30.0, 2.0),
        (40.0, 2.0),
    ],
)
def test_factor_follows_the_points(temp, want):
    assert factor(temp) == pytest.approx(want)


def test_factor_never_falls_as_the_water_warms():
    values = [factor(t / 10) for t in range(400)]
    assert values == sorted(values)


def test_factor_of_nonsense_leaves_the_minutes_alone():
    assert factor(float("nan")) == 1.0
    assert factor(float("inf")) == 1.0


def test_a_reading_counts_only_after_five_minutes_of_flow():
    need = PoolNeed()
    run(need, 0, 270, 26.0)
    assert need.water is None
    need.read(299.0, TODAY, 26.0, running=True)
    assert need.water is None
    need.read(300.0, TODAY, 26.0, running=True)
    assert need.water == 26.0


def test_a_stop_starts_the_five_minutes_again():
    need = PoolNeed()
    run(need, 0, 240, 26.0)
    need.read(270.0, TODAY, 26.0, running=False)
    run(need, 300, 240, 26.0)
    assert need.water is None
    run(need, 570, 30, 26.0)
    assert need.water == 26.0


def test_a_gap_in_readings_breaks_the_run():
    need = PoolNeed()
    run(need, 0, 240, 26.0)
    run(need, 421, 240, 26.0)  # 181 s after the last reading
    assert need.water is None
    need = PoolNeed()
    run(need, 0, 240, 26.0)
    run(need, 420, 60, 26.0)  # exactly 180 s: still steady
    assert need.water == 26.0


def test_time_going_backwards_breaks_the_run():
    need = PoolNeed()
    run(need, 1000, 240, 26.0)
    run(need, 900, 299, 26.0)
    assert need.water is None


def test_the_same_moment_twice_keeps_the_run():
    need = PoolNeed()
    run(need, 0, 270, 26.0)
    need.read(270.0, TODAY, 26.0, running=True)
    need.read(300.0, TODAY, 26.0, running=True)
    assert need.water == 26.0


def test_still_water_readings_are_ignored():
    need = PoolNeed()
    run(need, 0, 3600, 31.0, running=False)
    assert need.water is None


def test_an_unknown_reading_keeps_the_flow_timer():
    need = PoolNeed()
    run(need, 0, 270, None)
    need.read(300.0, TODAY, 25.0, running=True)
    assert need.water == 25.0


@pytest.mark.parametrize("temp", [-0.1, 45.1, float("nan"), float("inf")])
def test_readings_out_of_range_are_ignored(temp):
    assert settled(temp).water is None


@pytest.mark.parametrize("temp", [0.0, 45.0])
def test_range_edges_count(temp):
    assert settled(temp).water == temp


def test_bad_clock_is_ignored():
    need = PoolNeed()
    need.read(float("nan"), TODAY, 26.0, running=True)
    assert need.day is None
    assert need.last_ts is None


def test_warmest_reading_of_today_or_yesterday_wins():
    need = settled(28.0, YESTERDAY)
    run(need, 90_000, 300, 25.0)
    assert need.water == 28.0
    run(need, 100_000, 300, 29.0)
    assert need.water == 29.0


def test_yesterday_alone_until_today_has_a_reading():
    need = settled(23.0, YESTERDAY)
    need.read(90_000.0, TODAY, None, running=False)
    assert need.day == TODAY
    assert need.water == 23.0


def test_the_day_before_yesterday_still_counts_then_expires():
    need = settled(27.0, TODAY - timedelta(days=2))
    assert need.minutes(100, TODAY) == 150
    assert need.minutes(100, TODAY + timedelta(days=1)) == 100
    need.read(500_000.0, TODAY + timedelta(days=1), None, running=False)
    assert need.water is None
    assert need.days == {}


def test_older_days_drop_out_when_a_newer_one_has_a_reading():
    need = settled(30.0, TODAY - timedelta(days=5))
    run(need, 900_000, 300, 20.0)
    assert need.days == {TODAY: 20.0}
    assert need.water == 20.0


def test_a_late_reading_for_an_old_day_is_dropped():
    need = settled(20.0)
    run(need, 10_000, 300, 30.0, day=TODAY - timedelta(days=4))
    assert need.days == {TODAY: 20.0}
    assert need.day == TODAY


def test_no_reading_means_the_base_minutes():
    need = PoolNeed()
    assert need.water is None
    assert need.minutes(240, TODAY) == 240


@pytest.mark.parametrize(
    ("temp", "base", "want"),
    [
        (24.0, 240, 240),
        (10.0, 240, 120),
        (30.0, 240, 480),
        (20.0, 240, 210),  # 240 x 0.875
        (25.0, 100, 115),  # 116.7 rounds to 115
        (25.5, 30, 40),  # 37.5 rounds up to 40
        (10.0, 25, 15),  # 12.5 rounds to 15, which is over half
        (30.0, 900, 1380),  # never over 23 hours
        (10.0, 3000, 1380),  # the 23 hours wins over half the base
        (30.0, 1, 1),  # 2 rounds to 0, then half the base lifts it to 1
        (24.0, 1, 1),
    ],
)
def test_minutes(temp, base, want):
    assert settled(temp).minutes(base, TODAY) == want


def test_minutes_never_leave_half_to_double():
    for temp in range(46):
        need = settled(float(temp))
        for base in (7, 60, 133, 480):
            got = need.minutes(base, TODAY)
            assert base / 2 <= got <= 2 * base


def test_no_base_stays_no_base():
    need = settled(30.0)
    assert need.minutes(0, TODAY) == 0
    assert need.minutes(-5, TODAY) == -5


def test_restart_keeps_readings_but_not_the_flow_timer():
    need = settled(26.0)
    run(need, 1000, 240, 29.0)
    again = PoolNeed()
    again.load(json.loads(json.dumps(need.dump())))
    assert again.water == 26.0
    assert again.day == TODAY
    assert again.flowing_since is None
    again.read(1270.0, TODAY, 29.0, running=True)
    assert again.water == 26.0
    run(again, 1300, 300, 29.0)
    assert again.water == 29.0


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "x",
        {},
        {"days": "x", "day": 5},
        {"days": {"nope": 20.0, "2026-12-20": "warm"}},
        {"days": {"2026-12-20": float("nan")}, "day": "2026-13-40"},
        {"days": {"2026-12-20": 50.0}},
        {"days": {"2026-12-20": True}},
        {"days": {5: 20.0}},
    ],
)
def test_load_survives_garbage(data):
    need = PoolNeed()
    need.load(data)
    assert need.water is None
    assert need.minutes(240, TODAY) == 240
    run(need, 0, 300, 24.0)
    assert need.water == 24.0


def test_load_keeps_good_days_and_trims_old_ones():
    need = PoolNeed()
    need.load(
        {
            "days": {"2026-12-20": 22.0, "2026-12-19": 25.0, "2026-12-01": 30.0},
            "day": "2026-12-18",
        }
    )
    assert need.day == TODAY
    assert need.days == {TODAY: 22.0, YESTERDAY: 25.0}
    assert need.water == 25.0


def test_load_garbage_on_top_of_state_keeps_state():
    need = settled(26.0)
    need.load("broken")
    assert need.water == 26.0


def test_settle_time_is_five_minutes():
    assert pm.SETTLE_S == 300.0
