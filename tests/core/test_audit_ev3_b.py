# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The measured size of a car's battery when the first level of a charge is old."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ev import PackLearner

# By hand: 8 kW at the charger with a tenth lost is 7.2 kW, or 0.12 kWh a minute. In
# 100 minutes that is 12 kWh. From 40 % to 60 % is 20 points: 12 / 0.20 = 60 kWh.
KW = 8.0


def charge(pack: PackLearner, old: dict[int, float]) -> None:
    """A charge of 100 minutes, looked at every minute. `old` replaces some levels."""
    for minute in range(-2, 130):
        true = 40.0 + 0.2 * min(max(minute, 0), 100)
        on = 0 <= minute <= 100
        shown = old.get(minute, true)
        pack.update(100_000 + 60 * minute, shown, KW if on else 0.0, on)


@pytest.mark.parametrize("late", [0, 5, 15])  # 0 is the control
def test_r3_a_start_level_from_before_the_drive_does_not_change_the_size(
    late: int,
) -> None:
    """The car left with 45 % and came home with 40 %, which shows up minutes later.

    Taken from 45 %, the 12 kWh would be 15 points, and the battery 80 kWh. When the
    first true level comes after 15 minutes it is 43 %. The 85 minutes from there are
    10.2 kWh for 17 points, which is 60 kWh again.
    """
    pack = PackLearner()
    charge(pack, dict.fromkeys(range(-2, late), 45.0))
    assert pack.size.n == 1
    assert pack.size.value == pytest.approx(60, rel=0.01)


def test_r3_one_odd_level_during_the_charge_does_no_harm() -> None:
    """A single wrong reading of 5 % is no new start level."""
    pack = PackLearner()
    charge(pack, {30: 5.0})
    assert pack.size.value == pytest.approx(60, rel=0.01)
