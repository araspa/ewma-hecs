# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Only distinct, quiet home charging starts qualify for a meter warning."""

from __future__ import annotations

import json

import pytest

from custom_components.hecs.core.ev import MeterMatch


def idle(match, start=0, base=1.0):
    for offset in range(0, 180, 30):
        match.update(start + offset, base, 0.0)


def run(match, start=0, *, base=1.0, rise=6.0, car=6.0):
    idle(match, start, base)
    for offset in range(180, 360, 30):
        match.update(start + offset, base + rise, car)


@pytest.mark.parametrize("delay", [5, 15, 30, 45, 60])
def test_site_load_can_rise_before_the_vehicle_reports_power(delay):
    learner = MeterMatch()
    for i in range(6):
        start = i * 600
        for tick in range(0, 180, 5):
            learner.update(start + tick, 1.0 if tick < 180 - delay else 2.2, 0.0)
        for tick in range(180, 330, 30):
            learner.update(start + tick, 2.2, 1.2)
    assert learner.share.n == 6
    assert learner.seen == pytest.approx(1.0)
    assert learner.problem is None


def test_site_can_lag_and_the_vehicle_can_ramp_up():
    learner = MeterMatch()
    idle(learner)
    for t, site, car in [(180, 1, 1), (210, 2, 1), (240, 2, 3), (270, 4, 3)]:
        learner.update(t, site, car)
    for t in range(300, 570, 30):
        learner.update(t, 4, 3)
    assert learner.share.n == 1
    assert learner.share.value == pytest.approx(1)


@pytest.mark.parametrize("ends", [0, 30, 60, 90, 120])
def test_appliance_stopping_during_start_is_not_a_phase_error(ends):
    learner = MeterMatch()
    for i in range(7):
        start = i * 600
        idle(learner, start, 5)
        for elapsed in range(0, 240, 30):
            # Base load 1, an appliance takes 4, the vehicle takes 6.
            learner.update(start + 180 + elapsed, 11 if elapsed < ends else 7, 6)
    assert learner.share.n == 0
    assert learner.problem is None
    run(learner, 4200)
    assert learner.share.value == 1


def test_total_demand_falling_is_never_a_negative_vehicle_reading():
    learner = MeterMatch()
    run(learner)
    run(learner, 900, base=5, rise=-3, car=1)
    assert learner.share.n == 1
    assert learner.share.value == 1


@pytest.mark.parametrize("glitch", [0, 0.05, 0.4, 0.99])
def test_false_idle_readings_do_not_count_one_charge_six_times(glitch):
    learner = MeterMatch()
    run(learner)
    for t in range(360, 1800, 240):
        learner.update(t, 7, glitch)
        learner.update(t + 30, 7, glitch)
        for dt in range(60, 240, 30):
            learner.update(t + dt, 7, 6)
    assert learner.share.n == 1
    assert learner.share.value == 1
    run(learner, 1800)
    assert learner.share.n == 2


@pytest.mark.parametrize("rise", [0.0, 2.0, 6.0, 18.0])
def test_six_clean_sessions_reveal_real_missing_under_and_over_readings(rise):
    learner = MeterMatch()
    for i in range(5):
        run(learner, i * 360, rise=rise)
    assert learner.seen is None
    run(learner, 1800, rise=rise)
    assert learner.seen == pytest.approx(rise / 6)
    if rise == 6.0:
        assert learner.problem is None
    else:
        assert f"{rise / 6:.0%}" in learner.problem


@pytest.mark.parametrize(
    ("house", "car"),
    [(None, 6), (1, None), (float("nan"), 0), (-1, 0), (1, float("inf")), (1, -1)],
)
def test_invalid_or_missing_readings_disqualify_the_whole_start(house, car):
    learner = MeterMatch()
    idle(learner)
    learner.update(180, 7, 6)
    learner.update(210, house, car)
    for t in range(240, 480, 30):
        learner.update(t, 7, 6)
    assert learner.share.n == 0


def test_no_sample_after_a_gap_and_older_or_repeated_times_do_nothing():
    learner = MeterMatch()
    idle(learner)
    learner.update(180, 7, 6)
    learner.update(350, 7, 6)
    for t in range(380, 620, 30):
        learner.update(t, 7, 6)
    assert learner.share.n == 0
    run(learner, 700)
    before = learner.dump()
    run(learner, 700, rise=2)
    assert learner.dump() == before
    assert learner.share.n == 1


def test_one_old_score_is_archived_and_requalified_once_across_reboots():
    learner = MeterMatch()
    legacy = {"value": 0.25, "n": 10, "var": 1, "bias": -0.3, "err": 1.0}
    learner.load(legacy)
    assert learner.seen is None
    assert learner.problem is None
    assert learner.share.n == 0
    assert learner.dump()["previous"] == {"n": 10, "value": 0.25}
    for i in range(6):
        run(learner, i * 600)
        data = json.loads(json.dumps(learner.dump()))
        learner = MeterMatch()
        learner.load(data)
        for t in range(360, 600, 30):
            learner.update(i * 600 + t, 7, 6)  # still charging across the reload
        assert learner.share.n == i + 1
        assert learner.dump()["previous"] == {"n": 10, "value": 0.25}
    assert learner.seen == pytest.approx(1)
    assert learner.problem is None
    assert legacy["n"] == 10


def test_early_start_requires_the_owner_command_before_the_rise():
    learner = MeterMatch()
    learner.update(0, 1, 0)
    learner.update(30, 7, 0)
    for t in range(60, 240, 30):
        learner.update(t, 7, 6, sent_at=0)
    assert learner.share.value == 1
    learner.update(240, 7, 0)
    for t in range(270, 450, 30):
        learner.update(t, 7, 6, sent_at=240)
    assert learner.share.n == 1


def test_separate_zeros_cannot_add_up_to_an_idle_minute():
    learner = MeterMatch()
    run(learner, rise=1, car=1)
    for t in range(360, 660, 30):
        learner.update(t, 2, 0 if t % 60 == 0 else 1)
    for t in range(660, 960, 30):
        learner.update(t, 2, 1)
    assert learner.share.n == 1
