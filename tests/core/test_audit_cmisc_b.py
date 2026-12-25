# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Early leavings, a clock that was ahead, fair scores and a late battery test."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest

from custom_components.hecs.core.carcare import DepartLearner, SocCarry, TimerWriter
from custom_components.hecs.core.load import InDay, Skill
from custom_components.hecs.core.outside import OutsideWatch
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.core.selftest import (
    FAILED,
    PASSED,
    Order,
    Reading,
    SelfTest,
)

HOUR = 3600
DAY = 24 * HOUR
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)  # a Monday
T = NOW.timestamp()

# The same steps with the clock right all along are the control.
AHEAD = pytest.mark.parametrize(
    "ahead", [pytest.param(365 * DAY, id="year_ahead"), pytest.param(0, id="right")]
)


def saved(module: Any) -> Any:
    """What a restart gives back."""
    return json.loads(json.dumps(module.dump()))


@pytest.mark.parametrize(
    ("leaves", "ready"),
    [
        # 04:05 less 15 minutes is 03:50. 04:12 gives 03:57, rounded down to 03:55.
        pytest.param(time(4, 0), time(3, 45), id="0400"),
        pytest.param(time(4, 5), time(3, 50), id="0405"),
        pytest.param(time(4, 12), time(3, 55), id="0412"),
        pytest.param(time(4, 15), time(4, 0), id="0415_control"),
        pytest.param(time(7, 30), time(7, 15), id="0730_control"),
    ],
)
def test_gapcar_02_ready_fifteen_minutes_before_an_early_leaving(
    leaves: time, ready: time
) -> None:
    """A car that leaves just after 04:00 is ready 15 minutes before too."""
    learner = DepartLearner()
    for week in range(3):
        away = datetime.combine(NOW.date() + timedelta(weeks=week), leaves)
        learner.update(away - timedelta(hours=9), True)
        learner.update(away, False)
    assert learner.usual(0) == ready


@AHEAD
def test_gapcar_03_a_timer_written_while_the_clock_was_ahead(ahead: int) -> None:
    """A write saved with a time to come does not block the car's timer."""

    def decide(writer: TimerWriter, now: datetime, starts: int) -> Any:
        midnight = now.replace(hour=0, minute=0) + timedelta(days=1)
        window = (
            midnight + timedelta(hours=starts),
            midnight + timedelta(hours=5),
        )
        return writer.decide(
            now.timestamp(), window=window, now=now, current=(time(3), time(5))
        )

    before = TimerWriter()
    wrong = NOW - timedelta(hours=1) + timedelta(seconds=ahead)
    assert decide(before, wrong, 1) == (time(1), time(5))
    writer = TimerWriter()
    writer.load(saved(before))
    # An hour after the write the clock is right, and the window has moved.
    assert decide(writer, NOW, 2) == (time(2), time(5))
    # The half hour between two writes still holds.
    assert decide(writer, NOW + timedelta(minutes=29), 1) is None
    assert decide(writer, NOW + timedelta(minutes=30), 1) == (time(1), time(5))


def look(watch: OutsideWatch, ts: float, soc: float, *, charging: bool) -> None:
    """One reading: the battery at rest, or charged at 2 kW from the grid."""
    watch.update(
        ts,
        mode=SELF_USE,
        in_control=True,
        battery_in=2.0 if charging else 0.0,
        battery_out=0.0,
        grid_in=2.5 if charging else 0.3,
        grid_out=0.0,
        soc=soc,
    )


def charged_from_outside(watch: OutsideWatch, start: float) -> None:
    """Ten minutes of a charge that HECS did not ask for, 2 points in all."""
    for minute in range(11):
        look(watch, start + 60 * minute, 50 + minute / 5, charging=True)


@AHEAD
def test_gapcar_03_stepping_aside_while_the_clock_was_ahead(ahead: int) -> None:
    """HECS only watches for a day, also when the clock was wrong at the start."""
    before = OutsideWatch()
    charged_from_outside(before, T + ahead - 600)
    assert before.aside(T + ahead)
    watch = OutsideWatch()
    watch.load(saved(before))
    look(watch, T, 52, charging=False)
    # What was seen still counts: HECS watches on, for the day it promises.
    assert watch.aside(T + DAY - 1)
    assert not watch.aside(T + DAY)


@AHEAD
def test_gapcar_03_taking_back_while_the_clock_was_ahead(ahead: int) -> None:
    """After Take control back the signs are ignored for a week, not for a year."""
    before = OutsideWatch()
    before.take_back(T + ahead)
    watch = OutsideWatch()
    watch.load(saved(before))
    look(watch, T, 50, charging=False)
    charged_from_outside(watch, T + 6 * DAY)
    assert not watch.aside(T + 6 * DAY + 600)
    charged_from_outside(watch, T + 7 * DAY)
    assert watch.aside(T + 7 * DAY + 600)


@AHEAD
def test_gapcar_03_a_level_seen_while_the_clock_was_ahead(ahead: int) -> None:
    """A car level nobody has read for half a day is unknown, not the old one."""
    before = SocCarry()
    before.update(T + ahead, soc=50, kw=0, charging=False, pack_kwh=60)
    carry = SocCarry()
    carry.load(saved(before))
    seen = [
        carry.update(ts, soc=None, kw=0, charging=False, pack_kwh=60)
        for ts in (T, T + 12 * HOUR, T + 12 * HOUR + 1)
    ]
    assert seen == [50, 50, None]


@AHEAD
def test_gapcar_03_a_stuck_level_while_the_clock_was_ahead(ahead: int) -> None:
    """A level that is stuck during a charge is carried on from the energy put in."""
    before = SocCarry()
    before.update(T + ahead, soc=50, kw=0, charging=False, pack_kwh=60)
    carry = SocCarry()
    carry.load(saved(before))
    level = None
    for minute in range(21):
        level = carry.update(T + 60 * minute, soc=50, kw=9, charging=True, pack_kwh=60)
    # 9 kW for 20 minutes is 3 kWh; 2.7 of them reach a 60 kWh battery: 4.5 points.
    assert level == pytest.approx(54.5)


def ten_even_days() -> Skill:
    """Ten days of 10 kWh: the forecast is 10 % off, last week's figure 20 %."""
    skill = Skill()
    for _ in range(10):
        one_day(skill, 10, forecast=11, last_week=12)
    assert skill.value == 0.5
    return skill


def one_day(skill: Skill, used: float, *, forecast: float, last_week: float) -> None:
    """Score one Monday against a forecast and against the Monday before."""
    skill.load({"last": {"0": last_week}})
    skill.score(0, used, forecast)


@pytest.mark.parametrize(
    ("forecast", "last_week", "low", "high"),
    [
        # Errors on the 3 kWh day, each a tenth of the new average; 5 is the most.
        # 4.33 and 5.17: the averages become 0.523 and 0.68, so 0.23.
        pytest.param(16, 18.5, 0.22, 0.24, id="guess_over_five"),
        # 5.17 and 4.33: 0.59 and 0.613, so 0.04. The forecast was the worse one.
        pytest.param(18.5, 16, 0.03, 0.05, id="forecast_over_five"),
        # 4 and 4.33: 0.49 and 0.613, so 0.20.
        pytest.param(15, 16, 0.19, 0.21, id="both_under_control"),
        # 7 and 9: too far off to tell the two apart, so the day changes nothing.
        pytest.param(24, 30, 0.5, 0.5, id="both_over_control"),
    ],
)
def test_gapcar_04_a_very_small_day_counts_for_both_or_neither(
    forecast: float, last_week: float, low: float, high: float
) -> None:
    """The forecast and the simple guess are compared over the same days."""
    skill = ten_even_days()
    one_day(skill, 3, forecast=forecast, last_week=last_week)
    assert skill.value is not None
    assert low <= skill.value <= high
    assert skill.model.n == skill.simple.n


@pytest.mark.parametrize(
    "afternoon",
    [pytest.param(1.785, id="over_five"), pytest.param(1.5, id="under_control")],
)
def test_gapcar_04_the_correction_is_not_switched_on_by_a_day_it_lost(
    afternoon: float,
) -> None:
    """A correction that was further off than the plain forecast earns nothing."""
    in_day = InDay()
    predicted = dict.fromkeys(range(24), 0.3)
    even = {hour: 0.3 if hour < 13 else 0.36 for hour in range(24)}
    for _ in range(7):
        assert in_day.score(even, predicted)
    assert not in_day.on
    # A quiet morning lowers the forecast for the afternoon, and then the house uses
    # six times as much. Plain is 4.95 off, the lowered one 5.03.
    odd = {hour: 0.15 if hour < 13 else afternoon for hour in range(24)}
    assert in_day.score(odd, predicted)
    assert not in_day.on


def late_battery(mode: str, *, after: float, stops: float = 1e9) -> Any:
    """The house takes 1.0 kW; the battery obeys from `after` until `stops`."""

    def reading(ts: float) -> Reading:
        obeys = after <= ts - 30 < stops  # the request goes out at 30 seconds
        if not obeys:
            return Reading(0.0, 1.0, 50.0)
        if mode == HOLD:
            return Reading(0.0, 0.0, 50.0)
        if mode == CHARGE:
            return Reading(1.0, 0.0, 50.0)
        return Reading(0.0, 2.0, 50.0)

    return reading


def run_test(mode: str, reading: Any, every: int) -> tuple[SelfTest, list[Any]]:
    """Run a test of one step. Gives each change of mode with its time."""
    test = SelfTest()
    refused = test.start(0, [mode], reading(0), reserve_soc=10.0, max_soc=100.0)
    assert refused is None
    sent: list[Any] = []
    for ts in range(0, 600, every):
        order: Order | None = test.tick(ts, reading(ts))
        if order is not None and (not sent or sent[-1][1] != order.mode):
            sent.append((ts, order.mode))
    assert not test.active
    return test, sent


@pytest.mark.parametrize("mode", [HOLD, CHARGE, EXPORT])
@pytest.mark.parametrize(
    ("after", "every", "ends"),
    [
        # Two minutes are over at 150. A proof is 20 seconds of doing it.
        pytest.param(90, 10, 140, id="in_time_control"),
        pytest.param(110, 10, 160, id="ten_seconds_left"),
        pytest.param(120, 10, 170, id="last_reading"),
        pytest.param(100, 30, 180, id="slow_readings"),
    ],
)
def test_gapcoord_03_a_battery_that_answers_late_is_not_failed(
    mode: str, after: int, every: int, ends: int
) -> None:
    """A battery that is doing what was asked at the time limit may finish its proof."""
    test, sent = run_test(mode, late_battery(mode, after=after), every)
    assert [step.result for step in test.results] == [PASSED]
    assert sent == [(0, SELF_USE), (30, mode), (ends, SELF_USE)]


def test_gapcoord_03_the_next_step_still_gets_its_rest() -> None:
    """After a late proof the battery rests about 30 seconds before the next step."""
    test = SelfTest()
    answers = late_battery(HOLD, after=120)
    refused = test.start(0, [HOLD, CHARGE], answers(0), reserve_soc=10.0, max_soc=100.0)
    assert refused is None
    # Proven at 170, 20 seconds late. The readings go on every 10 seconds.
    for ts in range(0, 170, 10):
        test.tick(ts, answers(ts))
    modes = [test.tick(170, answers(170))]
    modes += [test.tick(ts, Reading(0.0, 1.0, 50.0)) for ts in range(180, 200, 10)]
    assert [order and order.mode for order in modes] == [SELF_USE] * 3
    asked = test.tick(200, Reading(0.0, 1.0, 50.0))
    assert asked is not None
    assert asked.mode == CHARGE


@pytest.mark.parametrize(
    ("mode", "note"),
    [
        (HOLD, "Asked the battery to hold; the least it gave was 0.0 kW"),
        (
            CHARGE,
            "Asked the battery to charge at 1.0 kW; the most it took was 1.0 kW",
        ),
        (
            EXPORT,
            "Asked the battery to sell at 1.0 kW; the most it gave was 2.0 kW, "
            "against 1.0 kW before",
        ),
    ],
)
@pytest.mark.parametrize(
    ("after", "stops", "ends"),
    [
        pytest.param(40, 50, 150, id="a_moment_early"),
        # Obeys at 140 and 150, and no longer at 160: the wait ends there.
        pytest.param(110, 125, 160, id="stops_during_the_proof"),
    ],
)
def test_gapcoord_03_a_moment_of_obeying_is_failed_and_said(
    mode: str, note: str, after: int, stops: int, ends: int
) -> None:
    """A battery that did it for a moment only fails, and the note says so."""
    test, sent = run_test(mode, late_battery(mode, after=after, stops=stops), 10)
    assert [(step.result, step.note) for step in test.results] == [
        (FAILED, f"{note}, but not for long enough to be sure.")
    ]
    assert sent == [(0, SELF_USE), (30, mode), (ends, SELF_USE)]
