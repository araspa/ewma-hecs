# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import math

from custom_components.hecs.core.hygiene import JumpGuard, SpikeFilter, Stale


def warmed(values=(1.0, 1.1, 0.9, 1.0, 1.05), **kw):
    spikes = SpikeFilter(**kw)
    for value in values:
        assert spikes.accept(value)
    return spikes


# SpikeFilter


def test_first_readings_are_kept_whatever_they_are():
    spikes = SpikeFilter()
    assert all(spikes.accept(v) for v in (1.0, 60.0, 0.5, 30.0))
    assert spikes.rejected == 0


def test_a_one_off_spike_is_refused():
    spikes = warmed()
    assert not spikes.accept(60.0)
    assert spikes.rejected == 1
    assert spikes.accept(1.0)


def test_a_drop_is_always_fine():
    spikes = warmed()
    assert spikes.accept(0.0)
    assert spikes.accept(1.0)  # the median, not above it


def test_a_modest_rise_is_fine():
    spikes = warmed()
    # median 1.0, MAD 0.05: z of 1.4 is 0.6745 * 0.4 / 0.05 = 5.4
    assert spikes.accept(1.4)


def test_the_floor_stops_a_flat_history_refusing_everything():
    spikes = warmed((1.0,) * 5)
    # MAD is 0, so the floor of 0.05 kW is used: z = 0.6745 * 0.4 / 0.05 = 5.4
    assert spikes.accept(1.4)
    assert not warmed((1.0,) * 5).accept(1.5)  # z = 6.7


def test_z_just_at_the_limit_is_accepted():
    spikes = warmed((1.0,) * 5, floor=0.6745, max_z=6.0)
    assert spikes.accept(7.0)  # z exactly 6
    assert not warmed((1.0,) * 5, floor=0.6745).accept(7.01)


def test_max_step_lets_a_rise_from_the_last_reading_through():
    calm = (1.1, 0.9, 1.05, 1.0, 1.0)
    spikes = warmed(calm, max_step=3.0)
    assert spikes.accept(4.0)  # 3.0 kW over the last accepted 1.0
    assert not warmed(calm, max_step=3.0).accept(4.1)


def test_zero_max_step_is_no_rule():
    spikes = warmed((1.0,) * 5)
    assert not spikes.accept(2.0)


def test_third_refusal_in_a_row_gets_through_and_is_kept():
    spikes = warmed()
    assert not spikes.accept(5.0)
    assert not spikes.accept(5.0)
    assert spikes.accept(5.0)
    assert spikes.rejected == 2
    # The run starts again after a reading gets through.
    assert not spikes.accept(5.0)
    assert not spikes.accept(5.0)
    assert spikes.accept(5.0)
    assert spikes.rejected == 4


def test_an_accepted_reading_breaks_the_run():
    spikes = warmed()
    assert not spikes.accept(5.0)
    assert not spikes.accept(5.0)
    assert spikes.accept(1.0)
    assert not spikes.accept(5.0)


def test_once_the_new_level_is_most_of_the_window_it_is_normal():
    spikes = warmed(size=5)
    for _ in range(3):
        for _ in range(2):
            spikes.accept(5.0)
        assert spikes.accept(5.0)
    # Three of five kept readings are 5.0, so 5.0 is the median.
    assert spikes.accept(5.0)


def test_the_window_holds_only_size_readings():
    spikes = warmed((1.0,) * 5, size=5)
    spikes.accept(0.0)  # pushes out one 1.0; median still 1.0
    assert not spikes.accept(2.0)
    spikes = warmed((1.0,) * 5, size=0)  # a nonsense size still keeps one
    assert spikes.accept(2.0)


def test_bad_numbers_are_refused_and_never_kept():
    spikes = SpikeFilter()
    for value in (math.nan, math.inf, -math.inf, -0.1):
        assert not spikes.accept(value)
    assert spikes.rejected == 4
    # Nothing was kept, so the first five readings are still free.
    assert all(spikes.accept(v) for v in (1.0, 50.0, 1.0, 1.0, 1.0))


def test_bad_numbers_do_not_count_towards_the_run():
    spikes = warmed()
    assert not spikes.accept(5.0)
    assert not spikes.accept(math.nan)
    assert not spikes.accept(5.0)
    assert spikes.accept(5.0)


# JumpGuard


def test_first_level_is_believed():
    guard = JumpGuard()
    assert guard.read(0, 50.0) == 50.0
    assert not guard.doubted


def test_small_steps_pass():
    guard = JumpGuard()
    guard.read(0, 50.0)
    assert guard.read(30, 65.0) == 65.0  # exactly max_jump


def test_one_read_of_zero_is_ignored():
    guard = JumpGuard()
    guard.read(0, 50.0)
    assert guard.read(30, 0.0) == 50.0
    assert guard.doubted
    assert guard.read(60, 50.0) == 50.0
    assert not guard.doubted


def test_a_real_jump_is_believed_after_hold():
    guard = JumpGuard()
    guard.read(0, 50.0)
    assert guard.read(10, 90.0) == 50.0
    assert guard.read(309, 95.0) == 50.0  # within 15 of 90, just short of hold
    assert guard.doubted
    assert guard.read(310, 85.0) == 85.0
    assert not guard.doubted


def test_a_doubted_level_that_wanders_starts_its_wait_again():
    guard = JumpGuard()
    guard.read(0, 50.0)
    guard.read(10, 90.0)
    assert guard.read(200, 5.0) == 50.0  # far from 90: a new doubt from here
    assert guard.read(320, 6.0) == 50.0
    assert guard.read(500, 4.0) == 4.0


def test_back_near_the_old_level_clears_the_doubt():
    guard = JumpGuard()
    guard.read(0, 50.0)
    guard.read(10, 90.0)
    assert guard.read(20, 60.0) == 60.0
    assert not guard.doubted
    assert guard.read(320, 90.0) == 60.0  # wait starts again


def test_none_gives_the_last_level_while_young():
    guard = JumpGuard()
    assert guard.read(0, None) is None
    guard.read(0, 50.0)
    assert guard.read(299, None) == 50.0
    assert guard.read(300, None) is None


def test_none_while_doubting_keeps_the_doubt():
    guard = JumpGuard()
    guard.read(0, 50.0)
    guard.read(10, 90.0)
    assert guard.read(100, None) == 50.0
    assert guard.doubted
    assert guard.read(310, 90.0) == 90.0


def test_out_of_range_and_bad_numbers_are_unknown():
    guard = JumpGuard()
    guard.read(0, 90.0)
    for value in (-1.0, 100.5, math.nan, math.inf):
        assert guard.read(10, value) == 90.0
    assert not guard.doubted
    assert guard.read(400, 101.0) is None
    assert guard.read(400, 100.0) == 100.0  # the edge is fine


def test_a_long_gap_accepts_whatever_comes_next():
    guard = JumpGuard()
    guard.read(0, 50.0)
    assert guard.read(3600, 90.0) == 50.0  # exactly an hour is not over it
    guard = JumpGuard()
    guard.read(0, 50.0)
    assert guard.read(3601, 90.0) == 90.0
    assert not guard.doubted


def test_doubting_for_over_an_hour_counts_as_a_long_gap():
    guard = JumpGuard(hold_s=10_000)
    guard.read(0, 50.0)
    guard.read(10, 90.0)
    assert guard.read(3601, 5.0) == 5.0


# Stale


def test_stale_needs_two_checks_in_a_row():
    stale = Stale()
    seen = {"solar": 0.0, "grid": 1000.0}
    assert stale.check(901, seen) == ()
    assert stale.check(960, seen) == ("solar",)
    assert stale.check(2000, seen) == ("solar",)  # grid is old for the first time
    assert stale.check(2001, seen) == ("grid", "solar")


def test_exactly_at_the_limit_is_not_stale():
    stale = Stale()
    seen = {"solar": 0.0}
    stale.check(900, seen)
    assert stale.check(900, seen) == ()


def test_reporting_again_clears_at_once():
    stale = Stale()
    stale.check(1000, {"solar": 0.0})
    assert stale.check(1001, {"solar": 1000.0}) == ()
    # And it needs two old checks again.
    assert stale.check(2000, {"solar": 1000.0}) == ()
    assert stale.check(2001, {"solar": 1000.0}) == ("solar",)


def test_unknown_or_missing_is_never_stale():
    stale = Stale()
    stale.check(1000, {"solar": None, "grid": math.nan, "car": 0.0})
    assert stale.check(1001, {"solar": None, "grid": math.nan}) == ()
    assert stale.check(1002, {"car": 0.0}) == ()
    assert stale.check(1003, {"car": 0.0}) == ("car",)
