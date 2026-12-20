# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import itertools
import math

import pytest

from custom_components.hecs.core import taper
from custom_components.hecs.core.taper import TaperLearner


def feed(learner, start, seconds, *, soc=50.0, step=10, free=True, **readings):
    """Charging while selling, one call every `step` seconds."""
    values = {"battery_in": 3.0, "battery_out": 0.0, "grid_out": 1.0} | readings
    ts = start
    while ts <= start + seconds:
        level = soc(ts) if callable(soc) else soc
        learner.update(ts, soc=level, free=free, **values)
        ts += step
    return ts


def teach(learner, soc, kw, samples=taper.MIN_SAMPLES, start=0):
    """Book `samples` clean minutes at one level."""
    ts = start
    for _ in range(samples):
        ts = feed(learner, ts, 60, soc=soc, battery_in=kw) + 1000
    return ts


def count(learner, soc):
    return learner.buckets[taper._bucket(soc)].n


def test_a_minute_of_selling_books_one_sample():
    learner = TaperLearner()
    feed(learner, 0, 50)
    assert count(learner, 50) == 0
    feed(learner, 60, 0)
    assert count(learner, 50) == 1
    assert learner.buckets[10].value == pytest.approx(3.0)


def test_the_sample_is_the_average_of_the_minute_at_the_average_level():
    learner = TaperLearner()
    for ts, kw, soc in ((0, 2.0, 59.0), (30, 3.0, 60.5), (60, 4.0, 62.0)):
        learner.update(
            ts, soc=soc, battery_in=kw, battery_out=0.0, grid_out=1.0, free=True
        )
    assert learner.buckets[12].value == pytest.approx(3.0)
    assert learner.buckets[11].n == 0


def test_at_most_one_sample_a_minute():
    learner = TaperLearner()
    feed(learner, 0, 300)
    assert count(learner, 50) == 4


@pytest.mark.parametrize(
    "readings",
    [
        {"battery_in": 0.19},
        {"battery_out": 0.06},
        {"grid_out": 0.14},
        {"battery_in": None},
        {"battery_out": None},
        {"grid_out": None},
        {"grid_out": math.nan},
    ],
)
def test_nothing_is_learned_unless_the_battery_was_offered_more(readings):
    learner = TaperLearner()
    feed(learner, 0, 600, **readings)
    assert learner.buckets[10].n == 0


def test_edges_of_the_thresholds_still_count():
    learner = TaperLearner()
    feed(learner, 0, 60, battery_in=0.2, battery_out=0.05, grid_out=0.15)
    assert count(learner, 50) == 1


def test_unknown_level_or_held_back_learns_nothing():
    learner = TaperLearner()
    feed(learner, 0, 600, soc=None)
    feed(learner, 0, 600, free=False)
    assert learner.known == 0
    assert all(b.n == 0 for b in learner.buckets)


def test_a_break_resets_the_minute():
    learner = TaperLearner()
    feed(learner, 0, 40)
    learner.update(50, soc=50, battery_in=3, battery_out=0, grid_out=0.0, free=True)
    feed(learner, 60, 50)
    assert count(learner, 50) == 0
    feed(learner, 120, 0)
    assert count(learner, 50) == 1


def test_holding_back_resets_the_minute():
    learner = TaperLearner()
    feed(learner, 0, 40)
    feed(learner, 50, 0, free=False)
    feed(learner, 60, 50)
    assert count(learner, 50) == 0


def test_a_long_silence_restarts_the_minute():
    learner = TaperLearner()
    learner.update(0, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(181, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 50) == 0
    learner.update(241, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 50) == 1


def test_a_gap_of_exactly_three_minutes_is_still_watched():
    learner = TaperLearner()
    learner.update(0, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(180, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 50) == 1


def test_time_going_backwards_restarts_the_minute():
    learner = TaperLearner()
    learner.update(100, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(50, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(105, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 50) == 0


def test_a_jump_in_level_restarts_the_minute():
    learner = TaperLearner()
    learner.update(0, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(30, soc=53.1, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(60, soc=53.1, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert all(b.n == 0 for b in learner.buckets)
    learner.update(90, soc=53.1, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 53.1) == 1


def test_a_jump_of_exactly_three_points_is_kept():
    learner = TaperLearner()
    learner.update(0, soc=50, battery_in=3, battery_out=0, grid_out=1, free=True)
    learner.update(60, soc=53, battery_in=3, battery_out=0, grid_out=1, free=True)
    assert count(learner, 51.5) == 1


def test_cap_needs_five_samples():
    learner = TaperLearner()
    teach(learner, 92, 1.5, samples=4)
    assert learner.cap(92) is None
    assert learner.known == 0
    teach(learner, 92, 1.5, samples=1, start=10_000)
    assert learner.cap(92) == pytest.approx(1.5)
    assert learner.cap(90) == pytest.approx(1.5)
    assert learner.cap(89.9) is None
    assert learner.cap(None) is None
    assert learner.cap(math.nan) is None
    assert learner.known == 1


def test_full_and_out_of_range_levels_use_the_end_buckets():
    learner = TaperLearner()
    teach(learner, 99, 0.8)
    assert learner.cap(100) == pytest.approx(0.8)
    assert learner.cap(140) == pytest.approx(0.8)
    teach(learner, 1, 4.0, start=20_000)
    assert learner.cap(-5) == pytest.approx(4.0)


def test_cap_never_rises_with_level_near_full():
    learner = TaperLearner()
    teach(learner, 80, 2.0)
    ts = teach(learner, 90, 3.0, start=20_000)
    assert learner.cap(90) == pytest.approx(2.0)
    teach(learner, 72, 1.5, start=ts)
    assert learner.cap(80) == pytest.approx(1.5)
    assert learner.cap(90) == pytest.approx(1.5)


def test_a_slow_reading_low_down_does_not_cap_the_levels_above():
    # A cold morning at 12% takes little. That says nothing about 50% or 80%.
    learner = TaperLearner()
    ts = teach(learner, 12, 0.6)
    assert learner.cap(12) == pytest.approx(0.6)
    assert learner.cap(50) is None
    ts = teach(learner, 50, 1.0, start=ts)
    teach(learner, 80, 2.0, start=ts)
    assert learner.cap(50) == pytest.approx(1.0)
    assert learner.cap(80) == pytest.approx(2.0)
    curve = learner.curve(5.0)
    assert curve[2] == pytest.approx(0.6)
    assert curve[3] == pytest.approx(5.0)
    assert curve[10] == pytest.approx(1.0)
    assert curve[11] == pytest.approx(5.0)
    assert curve[14] == pytest.approx(5.0)
    assert curve[16:] == pytest.approx((2.0, 2.0, 2.0, 2.0))
    # ten to full is hours, not most of a day
    assert learner.hours_to_full(10, 10, 5.0) < 6


def test_curve_without_samples_is_flat():
    assert TaperLearner().curve(5.0) == (5.0,) * 20


def test_curve_follows_what_was_learned_and_never_rises():
    learner = TaperLearner()
    teach(learner, 82, 3.0)
    ts = teach(learner, 92, 1.0, start=20_000)
    teach(learner, 97, 2.0, start=ts)
    curve = learner.curve(5.0)
    assert len(curve) == 20
    assert curve[:16] == (5.0,) * 16
    assert curve[16:] == (3.0, 3.0, 1.0, 1.0)
    assert all(a >= b for a, b in itertools.pairwise(curve))


def test_curve_is_capped_by_the_inverter():
    learner = TaperLearner()
    teach(learner, 50, 6.0)
    assert set(learner.curve(5.0)) == {5.0}


def test_hours_to_full_steps_through_the_curve():
    learner = TaperLearner()
    teach(learner, 92, 1.0)
    # 80-90%: 1 kWh at 5 kW, 90-100%: 1 kWh at 1 kW, both at 95%.
    hours = learner.hours_to_full(80, 10, 5.0)
    assert hours == pytest.approx((1 / 5 + 1 / 1) / 0.95)


def test_hours_to_full_handles_part_buckets_and_max_level():
    learner = TaperLearner()
    hours = learner.hours_to_full(82.5, 20, 4.0, max_soc=91, efficiency=1.0)
    assert hours == pytest.approx(20 * 0.085 / 4)


def test_hours_to_full_is_zero_when_there():
    learner = TaperLearner()
    assert learner.hours_to_full(100, 10, 5) == 0
    assert learner.hours_to_full(85, 10, 5, max_soc=80) == 0
    assert learner.hours_to_full(50, 0, 5) == 0
    assert learner.hours_to_full(math.nan, 10, 5) == 0


def test_hours_to_full_never_divides_by_zero():
    learner = TaperLearner()
    assert learner.hours_to_full(95, 10, 0.0, efficiency=1.0) == pytest.approx(10.0)
    assert learner.hours_to_full(95, 10, math.inf, efficiency=1) == pytest.approx(10)


def test_hours_to_full_guards_odd_efficiency():
    learner = TaperLearner()
    base = learner.hours_to_full(50, 10, 5, efficiency=1.0)
    assert learner.hours_to_full(50, 10, 5, efficiency=math.nan) == base
    assert learner.hours_to_full(50, 10, 5, efficiency=0.0) == pytest.approx(base * 2)
    assert learner.hours_to_full(50, 10, 5, efficiency=3.0) == base


def test_restart_keeps_the_curve_and_carries_on():
    learner = TaperLearner()
    teach(learner, 92, 1.0, samples=4)
    saved = learner.dump()
    again = TaperLearner()
    again.load(saved)
    assert again.buckets[18].n == 4
    assert again.cap(92) is None
    teach(again, 92, 1.0, samples=1, start=50_000)
    assert again.cap(92) == pytest.approx(1.0)
    assert again.known == 1


def test_load_drops_a_half_watched_minute():
    learner = TaperLearner()
    feed(learner, 0, 40)
    learner.load(learner.dump())
    feed(learner, 50, 20)
    assert learner.buckets[10].n == 0


@pytest.mark.parametrize(
    "data",
    [
        None,
        "junk",
        42,
        {},
        {"buckets": "junk"},
        {"buckets": [None, "x", {"value": math.nan}, {"value": 900, "n": 9}]},
        {"buckets": [{"value": 1.0, "n": "many"}] * 40},
    ],
)
def test_load_survives_garbage(data):
    learner = TaperLearner()
    teach(learner, 50, 2.0)
    learner.load(data)
    assert learner.known == 0
    assert learner.cap(50) is None
    assert len(learner.buckets) == 20
    assert learner.curve(3.0) == (3.0,) * 20


def test_dump_is_plain_data():
    learner = TaperLearner()
    teach(learner, 50, 2.0)
    saved = learner.dump()
    assert isinstance(saved["buckets"], list)
    assert len(saved["buckets"]) == 20
    assert saved["buckets"][10]["n"] == 5
