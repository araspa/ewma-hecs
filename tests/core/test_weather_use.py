# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Use that follows the weather: found when it is there, never made up."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.baseload import Baseload
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.session import Session
from custom_components.hecs.core.tariff import Tariff
from custom_components.hecs.core.weather_use import (
    WeatherUse,
    hidden,
    past_nights,
    weather_use,
)

START = datetime(2026, 5, 1, tzinfo=UTC)
FIRST = START.date()
FLAT = Tariff("Flat", base_rate=0.30, export_rate=0.05)
NIGHT = (1, 2, 3, 4)


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def swing(day: int) -> float:
    """Outside temperature that goes from 6 to 18 °C and back every 13 days."""
    return 6.0 + abs(day % 13 - 6) * 2


def heated(t_out: float, start: float = 16.0, slope: float = 0.02) -> float:
    return slope * max(start - t_out, 0.0)


def points(count, kw, t_out=swing):
    """Days from the first on, each with its use and the temperature outside."""
    return {
        FIRST + timedelta(days=i): (kw(i, t_out(i)), t_out(i)) for i in range(count)
    }


def rows(count, kw, t_out=swing, **values):
    """Whole days of hours in which the grid gives all that the house uses."""
    out = []
    for day in range(count):
        use = kw(t_out(day))
        for hour in range(24):
            ts = int((START + timedelta(days=day, hours=hour)).timestamp())
            fields = {"load": use, "grid_in": use, "t_out": t_out(day), **values}
            out.append(HourRow(ts=ts, seconds=3600.0, **fields))
    return out


def test_heating_and_its_start_are_found():
    use = weather_use(points(40, lambda _, t: 0.2 + heated(t)))
    assert use is not None
    assert use.heat is not None
    assert use.cool is None
    assert use.heat.start == 16
    assert use.heat.slope == pytest.approx(0.02)
    assert use.part(10) == pytest.approx(0.12)
    assert use.part(20) == 0


def test_cooling_is_found_apart_from_heating():
    def kw(_, t):
        return 0.2 + 0.05 * max(t - 24, 0.0) + heated(t)

    use = weather_use(points(60, kw, lambda day: 10.0 + abs(day % 21 - 10) * 2))
    assert use is not None
    assert use.heat is not None
    assert use.cool is not None
    assert (use.heat.start, use.cool.start) == (16, 24)
    assert use.cool.slope == pytest.approx(0.05)
    assert use.part(30) == pytest.approx(0.30)
    assert use.part(20) == 0


def test_something_left_on_does_not_bend_the_line():
    """300 W more from day 30 on changes one step, not the slope."""
    use = weather_use(points(60, lambda i, t: 0.2 + heated(t) + 0.3 * (i >= 30)))
    assert use is not None
    assert use.heat is not None
    assert use.heat.slope == pytest.approx(0.02)


def test_a_house_that_ignores_the_weather_has_no_line():
    noise = random.Random(4)
    use = weather_use(points(200, lambda _i, _t: 0.3 + noise.gauss(0, 0.03)))
    assert use is None


def test_use_that_grows_in_mild_weather_is_not_heating():
    assert weather_use(points(60, lambda _, t: 0.5 - heated(t))) is None


def test_too_few_days_or_one_temperature_say_nothing():
    assert weather_use({}) is None
    assert weather_use(points(8, lambda _, t: 0.2 + heated(t))) is None
    assert weather_use(points(60, lambda *_: 0.2, lambda _: 12.0)) is None


def test_days_far_apart_are_not_compared():
    spread = {
        FIRST + timedelta(days=4 * i): (0.2 + heated(swing(i)), swing(i))
        for i in range(60)
    }
    assert weather_use(spread) is None


# ------------------------------------------------------------ the past nights


def test_a_past_night_is_its_second_lowest_hour():
    night = rows(1, lambda _: 0.4)
    for hour, load in zip(NIGHT, (0.1, 0.3, 0.5, 0.9), strict=True):
        night[hour] = replace(night[hour], load=load)
    assert past_nights(night, clock, NIGHT) == {FIRST: (0.3, swing(0))}


def test_nights_that_say_nothing_are_left_out():
    away = rows(1, lambda _: 0.4, unusual_s=60.0)
    blind = [replace(row, t_out=None) for row in rows(1, lambda _: 0.4)]
    short = [replace(row, seconds=600.0) for row in rows(1, lambda _: 0.4)]
    for night in (away, blind, short, rows(1, lambda _: 0.4)[:3]):
        assert past_nights(night, clock, NIGHT) == {}


# ------------------------------------------------------- the always-on alert


def base(before, after, outside=None, use: WeatherUse | None = None) -> Baseload:
    """Three weeks, then one, each night with (kW, °C)."""
    found = Baseload()
    all_nights = [*before, *after]
    for i, (kw, _) in enumerate(all_nights):
        found.nights[FIRST + timedelta(days=100 + i)] = kw
    found.outside = {
        **{FIRST + timedelta(days=i): t for i, t in enumerate(outside or [])},
        **{
            FIRST + timedelta(days=100 + i): t
            for i, (_, t) in enumerate(all_nights)
            if t is not None
        },
    }
    found.follows = use.part if use else None
    return found


HEATER = weather_use(points(40, lambda _, t: 0.2 + heated(t)))
MILD, COLD = (0.32, 12.0), (0.44, 6.0)


def test_the_example_in_the_maths_guide():
    """440 W at 6 °C and 320 W at 12 °C are the same house with a heater."""
    house = base([MILD] * 21, [COLD] * 7, [6.0] * 3, HEATER)
    assert house.weather_w == 200
    assert house.change == pytest.approx(0)
    assert house.rising is False


def test_without_the_weather_the_same_nights_would_have_been_a_rise():
    assert base([(0.32, None)] * 21, [(0.44, None)] * 7).rising is True


def test_something_new_is_still_told_in_a_cold_week():
    house = base([MILD] * 21, [(0.64, 6.0)] * 7, [6.0] * 3, HEATER)
    assert house.change == pytest.approx(0.2 / 0.44)
    assert house.rising is True


def test_weather_not_seen_before_is_no_reason_to_tell():
    """A line drawn from milder nights does not say what a colder one takes."""
    assert base([MILD] * 21, [(0.9, 0.0)] * 7, None, HEATER).rising is None
    assert base([MILD] * 21, [COLD] * 7).rising is None


def test_like_nights_are_compared_when_there_is_no_line():
    before = [MILD] * 18 + [COLD] * 3
    assert base(before, [COLD] * 7).rising is False
    assert base(before, [(0.64, 6.0)] * 7).rising is True


def test_a_house_that_ignored_such_weather_before_is_told():
    """No line in a history that had such nights: the weather is not the reason."""
    assert base([MILD] * 21, [COLD] * 7, [6.0] * 3).rising is True


def test_too_few_temperatures_leave_it_as_it_was():
    before = [(0.32, None)] * 17 + [MILD] * 4
    assert base(before, [COLD] * 7).rising is True


# ------------------------------------------------ hidden heating and cooling


def test_hidden_heating_costs_what_its_own_kwh_cost():
    """0.02 kW a degree below 16 °C, all day, bought at 0.30."""
    count = 52  # four rounds of 13 days
    degrees = sum(max(16 - swing(day), 0) for day in range(count))
    found = hidden(rows(count, lambda t: 0.2 + heated(t)), FLAT, clock)
    assert len(found) == 1
    heat = found[0]
    assert (heat.cooling, heat.start, heat.days) == (False, 16, count)
    assert heat.kwh_a_degree == pytest.approx(0.48)
    assert heat.kwh == pytest.approx(0.48 * degrees)
    assert heat.cost == pytest.approx(0.48 * degrees * 0.30)


def test_own_sun_counts_as_free():
    whole = rows(52, lambda t: 0.4 + 2 * heated(t))
    half = [replace(row, grid_in=row.load / 2, pv=row.load / 2) for row in whole]
    assert hidden(half, FLAT, clock)[0].cost == pytest.approx(
        hidden(whole, FLAT, clock)[0].cost / 2
    )


def test_hidden_cooling():
    found = hidden(
        rows(52, lambda t: 0.2 + 0.05 * max(t - 24, 0), lambda d: 14 + swing(d)),
        FLAT,
        clock,
    )
    assert [(item.cooling, item.start) for item in found] == [(True, 24)]


def test_nothing_is_named_too_early_or_for_small_change():
    assert hidden(rows(39, lambda t: 0.2 + heated(t)), FLAT, clock) == []
    assert hidden(rows(60, lambda t: 0.2 + heated(t, slope=0.004)), FLAT, clock) == []
    assert hidden(rows(60, lambda _: 0.4), FLAT, clock) == []


def test_days_on_which_a_watched_car_charged_do_not_count():
    start = START + timedelta(days=50, hours=22)
    charge = Session(start.timestamp(), (start + timedelta(hours=5)).timestamp(), 10.0)
    house = rows(60, lambda t: 0.2 + heated(t))
    assert hidden(house, FLAT, clock)[0].days == 60
    assert hidden(house, FLAT, clock, [charge])[0].days == 58
