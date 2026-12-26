# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The measured size of a car's battery when the car reports one wrong level."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ev import PackLearner

# By hand: 8 kW at the charger with a tenth lost is 7.2 kW, or 0.12 kWh a minute. In
# 100 minutes that is 12 kWh. From 40 % to 60 % is 20 points: 12 / 0.20 = 60 kWh.
KW = 8.0


def measured(wrong: dict[int, float], *, every: int = 1) -> float | None:
    """The size after a charge of 100 minutes. `wrong` replaces some levels.

    HECS looks every minute, and the car reports its level every so many minutes.
    """
    pack = PackLearner()
    for minute in range(-2, 130):
        reported = minute // every * every
        true = 40.0 + 0.2 * min(max(reported, 0), 100)
        on = 0 <= minute <= 100
        pack.update(
            100_000 + 60 * minute, wrong.get(minute, true), KW if on else 0.0, on
        )
    return pack.size.value


@pytest.mark.parametrize("first", [2, 30, 60, 90, 96])
@pytest.mark.parametrize("shown_for", [1, 5, 15])  # 1 is the control
def test_lead_284_a_wrong_level_shown_for_a_while_does_not_change_the_size(
    first: int, shown_for: int
) -> None:
    """A car that reports every few minutes shows a wrong 5 % until its next report.

    The charge may then count from the next true level on, or not at all. A size of
    15 kWh for this car of 60 is wrong. The last charge ends while the 5 % is shown.
    """
    size = measured(dict.fromkeys(range(first, first + shown_for), 5.0))
    assert size is None or size == pytest.approx(60, rel=0.02)


def test_lead_284_two_wrong_levels_after_each_other_do_no_harm() -> None:
    """First 5 % for five minutes and then 6 %, before the true level is back."""
    wrong = dict.fromkeys(range(20, 25), 5.0) | dict.fromkeys(range(25, 30), 6.0)
    size = measured(wrong)
    assert size is None or size == pytest.approx(60, rel=0.02)


def test_lead_284_the_rest_of_the_charge_is_still_measured() -> None:
    """From minute 15 with 43 % to 60 % are 17 points and 85 minutes: 10.2 / 0.17."""
    size = measured(dict.fromkeys(range(10, 15), 5.0))
    assert size == pytest.approx(60, rel=0.02)


@pytest.mark.parametrize("every", [1, 5])
def test_lead_284_control_an_old_first_level_is_still_left_out(every: int) -> None:
    """The car came home with 40 % and first showed the 45 % from before the drive."""
    size = measured(dict.fromkeys(range(-2, 5), 45.0), every=every)
    assert size == pytest.approx(60, rel=0.02)
