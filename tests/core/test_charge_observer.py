# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The rate is observed at home and a suggested pause cannot survive a restart."""

import json
from math import inf, nan

import pytest

from custom_components.hecs.core.charge_observer import ChargeObserver


def sample(car, at, **changes):
    data = {"charging": True, "plugged": True, "home_kw": 3.6, "amps": 16, "soc": 50}
    car.observe(at, **(data | changes))


def stopped(car, at):
    sample(car, at, charging=False, home_kw=0, amps=0)


def run(car, start, duration=90):
    """One witnessed start, sustained draw and confirmed stop."""
    stopped(car, start)
    stopped(car, start + 30)
    for t in range(60, 60 + duration, 30):
        sample(car, start + t)
    stopped(car, start + 60 + duration)
    stopped(car, start + 90 + duration)


def test_three_independent_minutes_and_band_separation():
    car = ChargeObserver()
    for t in range(180):
        sample(car, t)
    assert car.typical_kw is None
    sample(car, 180)
    assert car.typical_kw == pytest.approx(3.6)
    sample(car, 210, amps=8)
    assert car.typical_kw is None
    sample(car, 240, soc=80)
    assert car.typical_kw is None
    sample(car, 270, soc=90)
    assert car.typical_kw is None
    sample(car, 300, amps=None)
    assert car.typical_kw is None
    sample(car, 330, soc=None)
    assert car.typical_kw is None
    sample(car, 360, amps=16.1, soc=59)
    assert car.typical_kw == pytest.approx(3.6)
    sample(car, 390, charging=False, home_kw=0)
    assert car.typical_kw is None  # active current contradicts idle power
    stopped(car, 420)
    assert car.typical_kw is None


def test_power_time_weighting_and_unknown_optional_band():
    car = ChargeObserver()
    sample(car, 0, amps=None, soc=None)
    for t in (0, 60, 120):
        for offset in (10, 11, 12, 13, 14, 15, 20):
            sample(car, t + offset, amps=None, soc=None, home_kw=3.9)
        sample(car, t + 60, amps=None, soc=None)
    # Trapezoids 3.75 kW for 50 seconds and 3.9 kW for 10 seconds.
    assert car.typical_kw == pytest.approx(3.775)
    sample(car, 190)
    assert car.typical_kw is None
    sample(car, 200, amps=None, soc=None, home_kw=9)
    assert car.typical_kw is None
    sample(car, 260, amps=None, soc=None, home_kw=9)
    sample(car, 320, amps=None, soc=None, home_kw=3.6)
    assert car.typical_kw is None  # too much observed spread


@pytest.mark.parametrize(
    "changes",
    [
        {"charging": None},
        {"charging": 1},
        {"charging": False},
        {"plugged": False},
        {"plugged": None},
        {"plugged": 1},
        {"home_kw": None},
        {"home_kw": nan},
        {"home_kw": -1},
        {"home_kw": True},
        {"home_kw": "3.6"},
        {"home_kw": 0},
        {"home_kw": 101},
        {"soc": nan},
        {"soc": 101},
        {"amps": 0},
        {"amps": True},
        {"amps": 129},
        {"amps": inf},
    ],
)
def test_uncertain_readings_break_the_learning_window(changes):
    car = ChargeObserver()
    sample(car, 0)
    sample(car, 30, **changes)
    sample(car, 60)
    assert not car.dump()["rates"]


def test_glitch_band_change_and_clock_jumps():
    car = ChargeObserver()
    for t in (0, 0, 91, 80):
        sample(car, t)
    sample(car, 110, home_kw=10.8)
    sample(car, 140)
    sample(car, 170, soc=95)
    sample(car, nan)
    sample(car, 230, soc=95)
    assert not car.dump()["rates"]


def test_repeated_stops_recommend_a_bounded_pause_then_expire():
    car = ChargeObserver()
    run(car, 0)
    assert car.wait_s is None
    for start, pause in ((210, 1200), (420, 2400), (630, 3600), (840, 3600)):
        run(car, start)
        assert car.wait_s == pause - 30
    for dt in range(60, 3600, 60):
        stopped(car, 990 + dt)
        assert car.wait_s == 3600 - dt
    stopped(car, 4590)
    assert car.wait_s is None


def test_partial_runs_single_readings_and_brief_idle_do_not_count():
    car = ChargeObserver()
    for t in range(0, 120, 30):
        sample(car, t)
    run(car, 120)
    assert car.wait_s is None
    run(car, 330, duration=30)
    assert car.wait_s is None
    for t in range(480, 600, 30):
        sample(car, t)
    stopped(car, 600)
    stopped(car, 615)
    assert car.wait_s is None
    sample(car, 630)
    assert car.wait_s is None
    stopped(car, 660)
    stopped(car, 690)
    assert car.wait_s == 1170
    sample(car, 720)
    assert car.wait_s is None


def test_long_run_or_old_stop_ends_the_streak():
    car = ChargeObserver()
    run(car, 0)
    run(car, 210, duration=930)
    run(car, 1260)
    assert car.wait_s is None
    for t in range(1470, 9000, 30):
        stopped(car, t)
    run(car, 9000)
    assert car.wait_s is None


@pytest.mark.parametrize(
    "changes", [{"plugged": False}, {"charging": None}, {"home_kw": None}]
)
def test_loss_of_evidence_clears_advice(changes):
    car = ChargeObserver()
    run(car, 0)
    run(car, 210)
    assert car.wait_s
    sample(car, 420, **changes)
    assert car.wait_s is None
    run(car, 450)
    assert car.wait_s is None


def test_telemetry_gap_clears_advice():
    car = ChargeObserver()
    run(car, 0)
    run(car, 210)
    assert car.wait_s
    stopped(car, 481)
    assert car.wait_s is None


def test_duplicate_times_never_hold_advice_over_a_new_charge():
    car = ChargeObserver()
    run(car, 0)
    run(car, 210)
    stopped(car, 390)
    assert car.wait_s == 1170
    sample(car, 390)
    assert car.wait_s is None


def test_two_draws_separated_by_idle_do_not_establish_a_run():
    car = ChargeObserver()
    run(car, 0)
    sample(car, 210)
    stopped(car, 240)
    sample(car, 270)
    stopped(car, 300)
    stopped(car, 330)
    assert car.wait_s is None


def test_only_bounded_aggregates_survive_restart():
    car = ChargeObserver()
    for t in range(0, 240, 30):
        sample(car, t)
    run(car, 240)
    run(car, 450)
    assert car.wait_s
    saved = json.loads(json.dumps(car.dump(), allow_nan=False))
    assert saved == {"version": 1, "rates": [[16, 1, 5, pytest.approx(3.6), 0.0]]}
    car.load(saved)
    assert car.typical_kw is None
    assert car.wait_s is None
    run(car, 660)
    assert car.wait_s is None
    sample(car, 870)
    assert car.typical_kw == pytest.approx(3.6)


def test_storage_is_finite_and_discards_malformed_bands():
    car = ChargeObserver()
    for amp in range(1, 100):
        sample(car, amp * 90, amps=amp)
        sample(car, amp * 90 + 60, amps=amp)
    saved = car.dump()
    assert len(saved["rates"]) == 64
    car.load({"version": 1, "rates": saved["rates"] * 2})
    assert car.dump() == saved
    for raw in (
        None,
        [],
        {},
        {"version": 1},
        {"version": True, "rates": saved["rates"]},
    ):
        car.load(raw)
        assert not car.dump()["rates"]
    invalid = [None, {}, [1], "12345"]
    for index, bad in enumerate((False, 6, 10**50, 10**400, -1)):
        row = [16, 1, 99, 3.6, 0.0]
        row[index] = bad
        invalid.append(row)
    car.load({"version": 1, "rates": invalid})
    assert not car.dump()["rates"]
