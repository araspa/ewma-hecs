# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
import random

import pytest

from custom_components.hecs.core.caution import KEEP_DAYS, Caution


def test_plan_on_blends_poor_and_middle():
    assert Caution(blend=0.0).plan_on(4.0, 10.0) == pytest.approx(10.0)
    assert Caution(blend=1.0).plan_on(4.0, 10.0) == pytest.approx(4.0)
    assert Caution(blend=0.5).plan_on(4.0, 10.0) == pytest.approx(7.0)


@pytest.mark.parametrize(
    ("poor", "middle"),
    [(None, 10.0), (4.0, None), (float("nan"), 10.0), (4.0, float("inf"))],
)
def test_plan_on_unknown_figure_is_none(poor, middle):
    assert Caution().plan_on(poor, middle) is None


def test_a_short_day_raises_and_a_good_day_lowers():
    caution = Caution()
    assert caution.day(10.0, 8.0) == pytest.approx(0.54)
    assert caution.day(10.0, 12.0) == pytest.approx(0.53)
    assert (caution.days, caution.short) == (2, 1)


def test_meeting_the_plan_exactly_is_not_short():
    caution = Caution()
    assert caution.day(10.0, 10.0) == pytest.approx(0.49)
    assert caution.short == 0


def test_blend_stays_between_zero_and_one():
    caution = Caution(blend=0.98)
    caution.day(10.0, 1.0)
    assert caution.blend == 1.0
    caution = Caution(blend=0.005)
    caution.day(10.0, 20.0)
    assert caution.blend == 0.0


@pytest.mark.parametrize(
    ("planned", "actual", "clipped"),
    [
        (10.0, 2.0, True),
        (0.0, 2.0, False),
        (-1.0, 2.0, False),
        (float("nan"), 2.0, False),
        (10.0, float("nan"), False),
        (None, 2.0, False),
        (10.0, None, False),
    ],
)
def test_days_that_cannot_be_judged_change_nothing(planned, actual, clipped):
    caution = Caution()
    assert caution.day(planned, actual, clipped=clipped) == 0.5
    assert (caution.blend, caution.days, caution.short) == (0.5, 0, 0)
    assert caution.recent == []


def test_hit_rate_needs_seven_days_and_keeps_thirty():
    caution = Caution()
    for _ in range(6):
        caution.day(10.0, 5.0)
    assert caution.hit_rate is None
    caution.day(10.0, 5.0)
    assert caution.hit_rate == 1.0
    for _ in range(KEEP_DAYS):
        caution.day(10.0, 15.0)
    assert len(caution.recent) == KEEP_DAYS
    assert caution.hit_rate == 0.0
    assert caution.days == 37


def test_share_of_short_days_settles_near_target():
    rng = random.Random(20261220)
    caution = Caution()
    poor, middle = 4.0, 10.0
    late_days = late_short = 0
    for n in range(4000):
        planned = caution.plan_on(poor, middle)
        actual = rng.uniform(2.0, 13.0)
        short = actual < planned
        caution.day(planned, actual)
        if n >= 1000:
            late_days += 1
            late_short += short
    assert late_short / late_days == pytest.approx(0.2, abs=0.07)
    assert caution.short / caution.days == pytest.approx(0.2, abs=0.07)


def test_restart_carries_on():
    caution = Caution()
    for actual in (5.0, 12.0, 12.0, 5.0, 12.0, 12.0, 12.0, 12.0):
        caution.day(10.0, actual)
    fresh = Caution()
    fresh.load(json.loads(json.dumps(caution.dump())))
    assert fresh.dump() == caution.dump()
    assert fresh.hit_rate == caution.hit_rate
    assert fresh.day(10.0, 5.0) == caution.day(10.0, 5.0)


@pytest.mark.parametrize(
    "garbage",
    [
        None,
        [],
        "x",
        {},
        {"blend": "high", "days": "x", "short": None, "recent": "yes"},
        {"blend": float("nan"), "days": float("inf")},
        {"blend": 7.0, "days": -3, "short": 9},
        {"blend": -1.0, "days": 2, "short": 9, "recent": [True, 1, "x", None, False]},
        {"recent": [True] * 50},
    ],
)
def test_load_survives_garbage(garbage):
    caution = Caution()
    caution.load(garbage)
    assert 0.0 <= caution.blend <= 1.0
    assert 0 <= caution.short <= caution.days
    assert len(caution.recent) <= KEEP_DAYS
    assert all(isinstance(x, bool) for x in caution.recent)
    caution.day(10.0, 5.0)
    json.dumps(caution.dump())
