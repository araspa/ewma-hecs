# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Seven day shapes, the today-so-far correction and the load skill score."""

from __future__ import annotations

from custom_components.hecs.core.load import (
    DAY_TRUST,
    InDay,
    LoadModel,
    Skill,
    day_index,
)

MONDAY, SATURDAY, SUNDAY = 0, 5, 6


def _day(base: float, peak_hour: int | None = None, peak: float = 0.0) -> dict:
    hours = dict.fromkeys(range(24), base)
    if peak_hour is not None:
        hours[peak_hour] = peak
    return hours


def test_each_day_of_the_week_learns_its_own_shape():
    model = LoadModel()
    for _ in range(8):
        model.learn_day(_day(0.5, 10, 3.0), {}, True, SATURDAY)  # pool cleaning
        model.learn_day(_day(0.5, 10, 0.5), {}, True, SUNDAY)
    saturday = model.predict(10, True, None, SATURDAY)
    sunday = model.predict(10, True, None, SUNDAY)
    assert saturday > sunday + 1.0
    # The pooled weekend shape sits between the two.
    assert sunday < model.predict(10, True, None) < saturday
    assert model.days_by_weekday == [0, 0, 0, 0, 0, 8, 8]


def test_a_new_day_leans_on_the_pooled_shape():
    model = LoadModel()
    for _ in range(6):
        model.learn_day(_day(1.0), {}, False, MONDAY)
    model.learn_day(_day(1.0), {}, False, 1)
    # Tuesday has been seen once, so it gets a small say next to the workday shape.
    model.days[1][9].value = 3.0
    weight = 1 / (1 + DAY_TRUST)
    expected = weight * 3.0 + (1 - weight) * model.work[9].get(0.0)
    assert abs(model.predict(9, False, None, 1) - expected) < 1e-9
    # A day never seen uses the pooled shape alone.
    assert model.predict(9, False, None, 3) == model.predict(9, False, None)


def test_a_weekday_holiday_runs_like_a_sunday():
    assert day_index(2, True) == SUNDAY
    assert day_index(SATURDAY, True) == SATURDAY
    assert day_index(2, False) == 2
    model = LoadModel()
    model.learn_day(_day(2.0), {}, True, 2)  # a Wednesday public holiday
    assert model.days_by_weekday[SUNDAY] == 1
    assert model.days_by_weekday[2] == 0


def test_day_shapes_survive_a_restart_and_old_saves_still_load():
    model = LoadModel()
    for _ in range(3):
        model.learn_day(_day(0.8, 18, 2.5), {}, False, 4)
    saved = model.dump()
    again = LoadModel()
    again.load(saved)
    assert again.predict(18, False, None, 4) == model.predict(18, False, None, 4)
    old = {k: v for k, v in saved.items() if k != "days"}
    older = LoadModel()
    older.load(old)  # saved by 1.3: no day shapes yet
    assert older.days_by_weekday == [0] * 7
    assert older.predict(18, False, None, 4) == older.predict(18, False, None)
    junk = LoadModel()
    junk.load({"days": ["nonsense", [None, "x"]]})
    assert junk.days_by_weekday == [0] * 7


def test_today_so_far_is_halved_and_kept_within_reason():
    assert InDay.ratio(10.0, 5.0, 6) == 1.2  # double, halved, capped at 1.4
    assert InDay.ratio(1.0, 5.0, 6) == 0.85  # far below, held at 0.7
    assert InDay.ratio(9.0, 5.0, 2) == 1.0  # too early in the day to say
    assert InDay.fade(1.2, 0) == 1.2
    assert 1.0 < InDay.fade(1.2, 6) < 1.1


def _scored(in_day: InDay, days: int, afternoon_follows: bool) -> None:
    predicted = dict.fromkeys(range(24), 1.0)
    for _ in range(days):
        actual = {
            h: (1.3 if h < 13 else (1.3 if afternoon_follows else 1.0))
            for h in range(24)
        }
        assert in_day.score(actual, predicted)


def test_today_so_far_switches_on_only_once_it_has_helped():
    helps = InDay()
    _scored(helps, 6, afternoon_follows=True)
    assert not helps.on  # not enough days yet
    _scored(helps, 2, afternoon_follows=True)
    assert helps.on
    assert helps.factor(1.15, 0) == 1.15
    hurts = InDay()
    _scored(hurts, 20, afternoon_follows=False)
    assert not hurts.on
    assert hurts.factor(1.15, 0) == 1.0
    again = InDay()
    again.load(helps.dump())
    assert again.on
    assert not InDay().score({1: 1.0}, {1: 1.0})


def test_the_load_forecast_is_scored_against_the_same_day_last_week():
    skill = Skill()
    assert skill.value is None
    for week in range(7):
        actual = 20.0 + (4.0 if week % 2 else -4.0)  # weeks swing up and down
        skill.score(MONDAY, actual, 20.5)
    assert skill.value is not None
    assert skill.value > 0.3  # the model clearly beats last Monday
    again = Skill()
    again.load(skill.dump())
    assert again.value == skill.value
    again.load({"last": {"9": 1.0, "0": "x"}})
    assert "9" not in again.last


def test_a_day_with_a_gap_is_compared_over_the_same_hours():
    """Totals would hold 20 measured hours against last week's 24."""
    by_hour, by_total = Skill(), Skill()
    for week in range(10):
        hours = dict.fromkeys(range(20 if week % 2 else 24), 1.0)
        by_hour.score(MONDAY, hours, dict(hours))  # the forecast was exact
        by_total.score(MONDAY, sum(hours.values()), sum(hours.values()))
    # Both days were the same, so last week's guess was exact too.
    assert by_hour.simple.value == 0.0
    assert by_hour.value is None  # nothing to beat, so no score
    assert by_total.value == 1.0  # the old totals made the forecast look perfect
    again = Skill()
    again.load(by_hour.dump())
    assert again.hours == by_hour.hours
    # Saved by 1.4: no hours yet, and the next day starts them.
    older = Skill()
    older.load({k: v for k, v in by_hour.dump().items() if k != "hours"})
    assert older.hours == {}
    older.load({"hours": {"0": {"3": 1.0, "30": 2.0, "4": "x", "5": True}, "9": {}}})
    assert older.hours == {"0": {"3": 1.0}}
