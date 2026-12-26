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


# ------------------------------------------------------------------- gapcar-06

NEAR_LIMIT = "Waiting: the house is near its power limit"
# 6 A at 230 V is 1.38 kW, the least this car takes.
WALLBOX = CarSpec("car", "Test car", volts=230, phases=1, min_amps=6, max_amps=32)
READY = CarState(True, False, soc=50.0, home=True)


def waits_for(spare_kw: float, used_kw: float, share: float) -> str:
    """What the status says on a 5 kW grid connection."""
    site = SiteState(ts=1000.0, export_kw=0.0, import_kw=used_kw, import_limit_kw=5.0)
    command = CarController(WALLBOX).decide(
        SOLAR, READY, site, spare_kw, sun_share=share
    )
    assert command.on is None
    return command.reason


@pytest.mark.parametrize("share", [0.25, 1.0])
def test_gapcar_06_the_status_names_the_grid_limit(share: float) -> None:
    """With enough sun and too little room, the car waits for room, not for sun.

    By hand: 2 kW is spare and at most 1.38 kW of it is needed. Of the 5 kW grid
    connection 4 kW is in use, so 1 kW is left: 4 A, under the 6 A it needs.
    """
    assert waits_for(2.0, 4.0, share) == NEAR_LIMIT


@pytest.mark.parametrize(
    ("spare", "used", "share", "need"),
    [
        (0.2, 0.0, 0.25, "0.3"),  # a quarter of 1.38 kW is 0.345
        (1.0, 0.0, 1.0, "1.4"),
        (0.2, 4.0, 0.25, "0.3"),  # neither the sun nor the room is enough
    ],
)
def test_gapcar_06_too_little_sun_still_reads_as_that(
    spare: float, used: float, share: float, need: str
) -> None:
    """Control: when the sun is short, the status names the sun."""
    assert waits_for(spare, used, share) == f"Waiting for {need} kW of spare sun"


# --------------------------------------------------- lead-75, request of fix-testq3


def look(controller: CarController, mode: str, car: CarState, ts: float) -> bool | None:
    """One decision at night, with no sun and no cheap power."""
    site = SiteState(ts=ts, export_kw=0.0, import_kw=0.5)
    return controller.decide(mode, car, site, 0.0).on


def stops(controller: CarController, mode: str, car: CarState) -> bool:
    """Whether HECS ends this charge within ten minutes of coming home."""
    return any(look(controller, mode, car, 30.0 * n) is False for n in range(1, 21))


def test_lead_75_only_a_switch_that_stayed_on_since_we_left_is_ours() -> None:
    """The charge after a trip is ours only if our switch caused it.

    By hand: with no spare sun a charge of ours ends within five minutes.
    """
    away = CarState(False, False, home=False, left_on=True)
    back = CarState(True, True, 7.36, soc=40.0, home=True, left_on=True)

    controller = CarController(WALLBOX)
    assert look(controller, CHEAP, away, 0) is None
    assert stops(controller, CHEAP, back)

    # Somebody switched it off and on again: it is not our switch any more.
    controller = CarController(WALLBOX)
    assert look(controller, CHEAP, away, 0) is None
    by_hand = CarState(True, True, 7.36, soc=40.0, home=True, left_on=False)
    assert not stops(controller, CHEAP, by_hand)

    # In mode Off, which is also Watch only, HECS sends nothing for it.
    controller = CarController(WALLBOX)
    assert look(controller, OFF, away, 0) is None
    assert not stops(controller, OFF, back)

    # It was never away, so nothing says that our switch started this charge.
    controller = CarController(WALLBOX)
    assert not stops(controller, CHEAP, back)
