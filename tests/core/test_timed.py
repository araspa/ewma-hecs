# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The end of a Charge now: hours of clock time, or measured energy."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.core import timed
from custom_components.hecs.core.timed import Ask


def test_hours_end_after_that_much_time() -> None:
    ask = Ask.new(1000.0, 2.0, None)
    assert not ask.done(1000.0 + 7199)
    assert ask.done(1000.0 + 7200)
    assert ask.choice == "2h"
    assert Ask.new(0.0, 1.5, None).choice == timed.OTHER


def test_energy_counts_only_what_was_measured() -> None:
    ask = Ask.new(0.0, None, 10.0)
    ask.add(0.0, 7.0)
    ask.add(60.0, 7.0)
    assert ask.added_kwh == pytest.approx(7 / 60)
    ask.add(90.0, None)  # unknown is not zero, and adds nothing
    ask.add(120.0, 7.0)
    assert ask.added_kwh == pytest.approx(7 / 60)
    ask.add(1000.0, 7.0)  # too long with no reading
    assert ask.added_kwh == pytest.approx(7 / 60)
    assert ask.left_kwh == pytest.approx(10 - 7 / 60)
    assert not ask.done(1e12)
    assert ask.choice == "10kwh"


def test_a_car_that_takes_nothing_for_long_is_full() -> None:
    ask = Ask.new(0.0, 4.0, None)
    assert not ask.full(0.0, True)
    assert not ask.full(timed.FULL_S - 1, True)
    assert not ask.full(timed.FULL_S, False)
    assert not ask.full(timed.FULL_S + 1, True)
    assert ask.full(2 * timed.FULL_S + 1, True)


def test_saved_values_come_back() -> None:
    hours = Ask.restore(Ask.new(100.0, 2.0, None).dump(), 200.0)
    assert hours
    assert (hours.until, hours.hours) == (7300.0, 2.0)
    energy = Ask.new(0.0, None, 20.0)
    energy.added_kwh = 4.5
    back = Ask.restore(energy.dump(), 100.0)
    assert back
    assert back.left_kwh == 15.5
    # An end that has passed is still an end: it is finished at once.
    assert Ask.restore({"hours": 1.0, "until": 5.0}, 1000.0)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"hours": 2.0},
        {"hours": 2.0, "until": "soon"},
        {"hours": float("nan"), "until": 10.0},
        {"hours": 2.0, "until": 10.0**12},
        {"hours": -1.0, "until": 10.0},
        {"hours": 2.0, "kwh": 10.0, "until": 10.0, "added": 0.0},
        {"kwh": 10.0},
        {"kwh": 10.0, "added": -1.0},
        {"kwh": 0.0, "added": 0.0},
        {"kwh": True, "added": 0.0},
    ],
)
def test_damaged_values_are_dropped(data: Any) -> None:
    assert Ask.restore(data, 0.0) is None
