# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Saved hours in which the battery meter was read the wrong way round."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.direction import turn_round, wrong_way
from custom_components.hecs.core.health import battery_sign_ok
from custom_components.hecs.core.ledger import HourRow

SIZE = 10.0


def days(count: int, flipped: bool = False, start: int = 0) -> list[HourRow]:
    """Days in which the battery fills for six hours, rests, and empties again."""
    rows, level = [], 20.0
    for hour in range(24 * count):
        clock = hour % 24
        kw = 1.0 if 9 <= clock < 15 else -1.0 if 17 <= clock < 23 else 0.0
        level += kw * 10
        came, went = max(kw, 0.0), max(-kw, 0.0)
        if flipped:
            came, went = went, came
        rows.append(
            HourRow(
                ts=(start * 24 + hour) * 3600,
                pv=1.5 * max(kw, 0.0),
                load=0.5 if 9 <= clock < 15 else max(-kw, 0.0),
                batt_in=came,
                batt_out=went,
                soc=level,
                seconds=3600,
            )
        )
    return rows


def test_hours_before_a_flip_are_found_and_turned_round():
    rows = days(3, flipped=True) + days(1, start=3)
    assert battery_sign_ok(rows, SIZE) is False
    found = wrong_way(rows, SIZE)
    assert found[-1] == (2 * 24 + 22) * 3600  # the last hour the battery was used
    for row in rows:
        if row.ts in found:
            assert not turn_round(row)
    right = days(4)
    assert [(r.batt_in, r.batt_out) for r in rows] == [
        (r.batt_in, r.batt_out) for r in right
    ]
    assert wrong_way(rows, SIZE) == []


def test_a_setting_that_is_still_wrong_is_left_for_the_owner():
    assert wrong_way(days(4, flipped=True), SIZE) == []


def test_three_good_hours_are_not_enough_and_four_are():
    before = days(3, flipped=True)
    after = days(1, start=3)
    assert wrong_way(before + after[: 9 + 3], SIZE) == []
    assert wrong_way(before + after[: 9 + 4], SIZE)


def test_a_sensor_that_changed_its_own_sign_only_loses_the_wrong_part():
    """Right, then wrong after an update of the inverter, then flipped by the owner."""
    rows = days(3) + days(2, flipped=True, start=3) + days(1, start=5)
    found = wrong_way(rows, SIZE)
    assert min(found) > (2 * 24 + 22) * 3600
    assert max(found) == (4 * 24 + 22) * 3600


def test_a_few_odd_hours_change_nothing():
    rows = days(5)
    for row in rows:
        if (row.ts // 3600) % 24 in (9, 17):  # late by an hour, twice a day
            row.batt_in, row.batt_out = row.batt_out, row.batt_in
    assert wrong_way(rows, SIZE) == []


@pytest.mark.parametrize("rows", [[], days(1)[:3]])
def test_too_little_to_say(rows: list[HourRow]):
    assert wrong_way(rows, SIZE) == []
    assert wrong_way(rows, 0) == []


def test_hours_with_no_level_or_a_gap_say_nothing():
    rows = days(3, flipped=True) + days(1, start=3)
    for row in rows:
        row.soc = None
    assert wrong_way(rows, SIZE) == []
    assert wrong_way(days(3, flipped=True)[::2] + days(1, start=3)[::2], SIZE) == []


def test_house_use_is_worked_out_again_only_when_it_was_not_measured():
    """1 kWh from the battery ran the house. Read as charging, the use came out as 0."""
    row = HourRow(ts=0, batt_in=1.0, load=0.0, seconds=3600)
    assert turn_round(row)
    assert (row.batt_in, row.batt_out, row.load) == (0.0, 1.0, 1.0)
    row = HourRow(ts=0, pv=3.0, batt_out=2.0, load=5.0, ev=4.0, flex=1.0, seconds=3600)
    assert turn_round(row)
    assert (row.batt_in, row.load, row.ev, row.flex) == (2.0, 1.0, 1.0, 0.0)
    row = HourRow(ts=0, batt_in=1.0, load=1.1, seconds=3600)
    assert not turn_round(row)
    assert row.load == 1.1
