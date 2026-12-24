# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: corrections that were counted twice in the plan."""

from __future__ import annotations

from datetime import date

import pytest

from custom_components.hecs.core.planner import Slot

from .common import FLAT, House, at
from .test_learning import saved_day

DAY = date(2026, 6, 10)  # a Wednesday
ONE = "2026-06-10T13:00"


async def afternoon(house: House, real: list[float], away: list[float]) -> None:
    """One o'clock in a house that normally uses 1 kWh in every hour.

    `real` is what each hour since midnight used, `away` how much of each hour the
    house was set to Away or Guests. The correction for today has earned its place.
    """
    house.freezer.move_to(at(ONE))
    house.battery, house.load = 0.0, real[-1]
    await house.start({"plan": FLAT, "ai_task": "ai_task.test", "ai_vote": True})
    hub = house.hub
    assert hub.load_model.learn_day(dict.fromkeys(range(24), 1.0), {}, rest_day=False)
    for _ in range(8):
        hub.in_day.plain.update(0.2)
        hub.in_day.scaled.update(0.1)
    assert hub.in_day.on
    for row, kwh, share in zip(saved_day(DAY), real, away, strict=False):
        row.load = row.grid_in = kwh
        row.unusual_s = 3600 * share
        hub.ledger.rows[row.ts] = row


def planned(house: House, when: str) -> Slot:
    """The half hour of the plan that starts then, as made at one o'clock."""
    slots = house.hub.build_slots(at(ONE).timestamp())
    return next(s for s in slots if s.start == at(when))


def rest_of_today(house: House) -> float:
    """House use from half past one to midnight in the plan."""
    slots = house.hub.build_slots(at(ONE).timestamp())
    return sum(s.load for s in slots[1:] if s.start.date() == DAY)


# ------------------------------------------------ judge-10: Away and Guests, then today


@pytest.mark.parametrize(
    ("setting", "used", "kw"),
    [
        # Away expects 0.6 of 1 kW and 0.6 was used: the day is right on its forecast.
        ("away", 0.6, 0.6),
        # Guests expects 1.25 of 1 kW and 1.25 was used.
        ("guests", 1.25, 1.25),
        pytest.param("normal", 1.0, 1.0, id="control-normal"),
    ],
)
async def test_judge_10_away_and_guests_are_counted_once(
    house: House, setting: str, used: float, kw: float
) -> None:
    """A house that uses what Away or Guests expects keeps that forecast."""
    share = 0.0 if setting == "normal" else 1.0
    await afternoon(house, [used] * 13, [share] * 13)
    select = house.entity("select", "household")
    await house.call("select.select_option", select, option=setting)
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)
    assert rest_of_today(house) == pytest.approx(10.5 * kw, abs=0.01)
    # Tomorrow was never touched by the correction for today.
    slot = planned(house, "2026-06-11T10:00")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)


@pytest.mark.parametrize(
    ("setting", "kw"),
    [
        # Away expects 13 x 0.6 = 7.8 and 9.36 was used: 1.2 times as much. Half of
        # that counts, and it fades: 0.6 x (1 + 0.1 x 0.85 ^ 0.5) = 0.6553.
        ("away", 0.6553),
        # The same 0.72 an hour in a normal house is 0.72 times as much:
        # 1 - 0.14 x 0.85 ^ 0.5 = 0.8709. This passed before.
        pytest.param("normal", 0.8709, id="control-normal"),
    ],
)
async def test_judge_10_a_day_that_differs_is_still_corrected(
    house: House, setting: str, kw: float
) -> None:
    """Use above what Away expects still lifts the rest of the day."""
    share = 0.0 if setting == "normal" else 1.0
    await afternoon(house, [0.72] * 13, [share] * 13)
    house.hub.house = setting
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.0005)


@pytest.mark.parametrize(
    ("setting", "real", "away", "kw"),
    [
        # Home again at one. The hours away say nothing about a house with people in.
        pytest.param("normal", [0.6] * 13, [1.0] * 13, 1.0, id="came-home"),
        # Left at half past eight: 8 h at 1, one at 0.8 and 4 h at 0.6, as expected.
        pytest.param(
            "away",
            [1.0] * 8 + [0.8] + [0.6] * 4,
            [0.0] * 8 + [0.5] + [1.0] * 4,
            0.6,
            id="left",
        ),
        pytest.param("away", [1.0] * 13, [0.0] * 13, 0.6, id="control-leaves-now"),
    ],
)
async def test_judge_10_each_hour_has_the_setting_it_was_lived_in(
    house: House, setting: str, real: list[float], away: list[float], kw: float
) -> None:
    """Changing Away in the middle of a day does not make the day look odd."""
    await afternoon(house, real, away)
    house.hub.house = setting
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)
