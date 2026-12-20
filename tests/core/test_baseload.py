# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
import math
from datetime import date, timedelta

import pytest

from custom_components.hecs.core.baseload import Baseload

START = date(2026, 1, 1)


def night(base, day, kws, hours=(1, 2, 3, 4)):
    for hour, kw in zip(hours, kws, strict=False):
        base.add(day, hour, kw)
    base.close(day)


def nights(base, kws, start=START):
    """One steady night per figure, starting on `start`."""
    for i, kw in enumerate(kws):
        night(base, start + timedelta(days=i), (kw, kw, kw, kw))
    return start + timedelta(days=len(kws))


def test_night_figure_is_the_second_lowest_hour():
    base = Baseload()
    night(base, START, (0.30, 0.05, 0.25, 0.40))
    assert base.nights == {START: 0.25}


def test_three_hours_make_a_night_two_do_not():
    base = Baseload()
    night(base, START, (0.3, 0.2, 0.4), hours=(1, 2, 3))
    assert base.nights == {START: 0.3}
    night(base, START + timedelta(days=1), (0.3, 0.2), hours=(1, 4))
    assert len(base.nights) == 1


def test_only_hours_one_to_four_count():
    base = Baseload()
    for hour in (0, 5, 23, -1, 24):
        base.add(START, hour, 0.1)
    assert base.hours == {}
    night(base, START, (0.2, 0.2, 0.2, 9.0), hours=(1, 2, 3, 5))
    assert base.nights == {START: 0.2}


def test_bad_input_is_ignored():
    base = Baseload()
    for kw in (-0.1, math.nan, math.inf):
        base.add(START, 1, kw)
    base.add(START, True, 0.1)
    assert base.hours == {}


def test_same_hour_twice_keeps_the_later_value():
    base = Baseload()
    base.add(START, 1, 0.9)
    base.add(START, 1, 0.2)
    night(base, START, (0.2, 0.2), hours=(2, 3))
    assert base.nights == {START: 0.2}


def test_a_finished_night_takes_no_more_hours():
    base = Baseload()
    night(base, START, (0.2, 0.2, 0.2))
    base.add(START, 4, 0.01)
    assert base.hours == {}
    base.close(START)
    assert base.nights == {START: 0.2}


def test_closing_a_day_finishes_earlier_open_nights_too():
    base = Baseload()
    later = START + timedelta(days=1)
    for hour in (1, 2, 3):
        base.add(START, hour, 0.2)
        base.add(later, hour, 0.3)
    base.close(later)
    assert base.nights == {START: 0.2, later: 0.3}
    assert base.hours == {}


def test_closing_leaves_later_open_nights_alone():
    base = Baseload()
    later = START + timedelta(days=1)
    base.add(later, 1, 0.3)
    base.close(START)
    assert base.hours == {later: {1: 0.3}}


def test_open_nights_never_closed_are_dropped():
    base = Baseload()
    for i in range(10):
        base.add(START + timedelta(days=i), 1, 0.2)
    assert len(base.hours) == 7
    assert min(base.hours) == START + timedelta(days=3)


def test_keeps_the_last_35_nights():
    base = Baseload()
    nights(base, [0.1] * 40)
    assert len(base.nights) == 35
    assert min(base.nights) == START + timedelta(days=5)


def test_watts_needs_three_nights():
    base = Baseload()
    nights(base, [0.2, 0.2])
    assert base.watts is None
    assert base.yearly_kwh() is None
    assert base.yearly_cost(0.30) is None
    nights(base, [0.2], START + timedelta(days=2))
    assert base.watts == 200.0


def test_watts_is_the_median_of_the_last_week_rounded_to_5_w():
    base = Baseload()
    nights(base, [5.0] * 3 + [w / 1000 for w in (180, 212, 213, 190, 300, 100, 200)])
    # Last 7: 0.180 0.212 0.213 0.190 0.300 0.1 0.2; median 0.2 kW.
    assert base.watts == 200.0
    base = Baseload()
    nights(base, [0.2124] * 3)
    assert base.watts == 210.0
    base = Baseload()
    nights(base, [0.2126] * 3)
    assert base.watts == 215.0


def test_yearly_figures():
    base = Baseload()
    nights(base, [0.25] * 3)
    assert base.yearly_kwh() == pytest.approx(2190.0)
    assert base.yearly_cost(0.30) == pytest.approx(657.0)
    assert base.yearly_cost(math.nan) is None


def test_change_needs_five_nights_each_side():
    base = Baseload()
    nights(base, [0.2] * 11)  # 7 recent, only 4 before
    assert base.change is None
    assert not base.rising
    base = Baseload()
    nights(base, [0.2] * 12)
    assert base.change == pytest.approx(0.0)


def test_change_compares_last_week_with_the_three_before():
    base = Baseload()
    # Seven old nights that fall outside the window must not count.
    nights(base, [9.0] * 7 + [0.2] * 21 + [0.25] * 7)
    assert base.change == pytest.approx(0.25)
    assert base.rising


def test_rising_needs_a_fifth_and_30_watts():
    base = Baseload()
    nights(base, [0.2] * 21 + [0.24] * 7)  # +20% and +40 W
    assert base.rising
    base = Baseload()
    nights(base, [0.1] * 21 + [0.129] * 7)  # +29% but only 29 W
    assert not base.rising
    base = Baseload()
    nights(base, [0.2] * 21 + [0.238] * 7)  # +19%
    assert not base.rising


def test_change_from_nothing_is_none():
    base = Baseload()
    nights(base, [0.0] * 21 + [0.2] * 7)
    assert base.change is None
    assert not base.rising


def test_restart_in_the_middle_of_a_night_carries_on():
    base = Baseload()
    end = nights(base, [0.2] * 28)
    base.add(end, 1, 0.3)
    base.add(end, 2, 0.3)
    saved = json.loads(json.dumps(base.dump()))
    again = Baseload()
    again.load(saved)
    assert again.nights == base.nights
    again.add(end, 3, 0.3)
    again.close(end)
    assert again.nights[end] == 0.3
    assert again.watts == 200.0


def test_load_skips_damage():
    base = Baseload()
    base.load(
        {
            "nights": [
                ["2026-01-01", 0.2],
                ["2026-01-02", math.nan],
                ["2026-13-01", 0.2],
                [5, 0.2],
                ["2026-01-03", -1],
                ["2026-01-04", True],
                ["2026-01-05"],
                "junk",
            ],
            "hours": [
                ["2026-01-09", 1, 0.3],
                ["2026-01-09", 2.0, 0.3],
                ["2026-01-09", True, 0.3],
                ["2026-01-09", 7, 0.3],
                ["2026-01-09", 3, "x"],
                ["2026-01-01", 1, 0.3],  # night already finished
                ["bad", 1, 0.3],
                [1, 2],
            ],
        }
    )
    assert base.nights == {START: 0.2}
    assert base.hours == {date(2026, 1, 9): {1: 0.3}}


@pytest.mark.parametrize(
    "garbage", [None, 5, "x", [], {}, {"nights": 5, "hours": "abc"}]
)
def test_load_accepts_garbage(garbage):
    base = Baseload()
    nights(base, [0.2] * 3)
    base.load(garbage)
    if isinstance(garbage, dict):
        assert base.nights == {}
    else:
        assert len(base.nights) == 3


def test_load_trims_to_the_limits():
    big = {
        "nights": [[(START + timedelta(days=i)).isoformat(), 0.2] for i in range(50)],
        "hours": [
            [(START + timedelta(days=100 + i)).isoformat(), 1, 0.2] for i in range(10)
        ],
    }
    base = Baseload()
    base.load(big)
    assert len(base.nights) == 35
    assert len(base.hours) == 7
