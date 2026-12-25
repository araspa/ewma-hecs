# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The measured size of a car's battery, and what the car's status says it waits for."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ev import (
    CHEAP,
    OFF,
    SOLAR,
    CarController,
    CarSpec,
    CarState,
    PackLearner,
    SiteState,
)

# ------------------------------------------------------------------- gapcar-05

# By hand: 8 kW at the charger with a tenth lost puts 7.2 kW into the car. That is
# 0.12 kWh a minute, and 0.12 / 60 kWh = 0.2 points a minute. So 100 minutes put
# 12 kWh in and lift the level by 20 points, and 12 / 0.20 = 60 kWh.
KW = 8.0
POINTS = 0.2


def level(minute: int, late: int, stops: tuple[int, ...] = ()) -> float:
    """The level shown `late` minutes after it was true. It charges for 100 minutes.

    A pause of 10 minutes begins at each minute in `stops`.
    """
    charged = 0
    for past in range(max(minute - late, 0)):
        charged += charging(past, stops)
    return 40.0 + POINTS * charged


def charging(minute: int, stops: tuple[int, ...] = ()) -> bool:
    """Whether the car charges in the minute after this one."""
    paused = sum(10 for stop in stops if minute >= stop + 10)
    if any(stop <= minute < stop + 10 for stop in stops):
        return False
    return minute - paused < 100


def follow(
    pack: PackLearner, start: int, late: int, stops: tuple[int, ...] = ()
) -> None:
    """One charge, looked at every minute, and the hour after it.

    A reading holds for the minute that led up to it, as in the learner, so the
    first look at a running car has nothing to count yet.
    """
    for minute in range(-2, 200):
        on = minute == 0 or (minute > 0 and charging(minute - 1, stops))
        shown = level(minute, late, stops)
        pack.update(start + 60 * minute, shown, KW if on else 0.0, on)


@pytest.mark.parametrize("late", [0, 5, 15, 20])  # 0 is the control
def test_gapcar_05_a_level_that_comes_late_does_not_change_the_size(late: int) -> None:
    """The rise is taken once the last level of the charge has had time to arrive."""
    pack = PackLearner()
    for number in range(3):
        follow(pack, 100_000 * (number + 1), late)
    assert pack.size.n == 3
    size, measured = pack.estimate(75)
    assert measured
    assert size == pytest.approx(60, rel=0.01)


@pytest.mark.parametrize("late", [0, 15])
def test_gapcar_05_a_short_pause_is_part_of_the_same_charge(late: int) -> None:
    """A level still on its way when the charge goes on is not counted twice.

    By hand: pauses add no energy and no level, so it is 12 kWh and 20 points still.
    """
    pack = PackLearner()
    follow(pack, 100_000, late, stops=(80,))
    assert pack.size.n == 1
    assert pack.size.value == pytest.approx(60, rel=0.02)


def test_gapcar_05_one_odd_level_after_the_charge_does_not_stay() -> None:
    """A single wrong reading in the minutes after a charge does no harm."""
    pack = PackLearner()
    for minute in range(-2, 160):
        shown = 100.0 if minute == 105 else level(minute, 0)
        on = 0 <= minute <= 100
        pack.update(100_000 + 60 * minute, shown, KW if on else 0.0, on)
    assert pack.size.n == 1
    assert pack.size.value == pytest.approx(60, rel=0.01)


def test_gapcar_05_a_level_long_after_the_charge_is_not_part_of_it() -> None:
    """A level that rises half an hour later has another cause."""
    pack = PackLearner()
    for minute in range(-2, 160):
        shown = 90.0 if minute >= 130 else level(minute, 0)
        on = 0 <= minute <= 100
        pack.update(100_000 + 60 * minute, shown, KW if on else 0.0, on)
    assert pack.size.value == pytest.approx(60, rel=0.01)
