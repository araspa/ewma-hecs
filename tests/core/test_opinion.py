# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The outside forecast only counts once it has been the better one."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.opinion import factor, weight


def test_no_say_before_ten_scored_days() -> None:
    assert weight(0.05, 0.30, 9) == 0
    assert weight(0.05, 0.30, 10) > 0


def test_no_say_when_it_is_not_the_better_one() -> None:
    assert weight(0.20, 0.20, 50) == 0
    assert weight(0.30, 0.20, 50) == 0
    assert weight(None, 0.20, 50) == 0
    assert weight(0.10, None, 50) == 0
    assert weight(0.10, 0.0, 50) == 0


def test_the_share_grows_with_the_lead_and_stops_at_a_half() -> None:
    assert weight(0.15, 0.20, 50) == pytest.approx(0.25)
    assert weight(0.01, 0.20, 50) == 0.5


def test_the_forecast_moves_part_of_the_way() -> None:
    assert factor(0.5, 12.0, 10.0) == pytest.approx(1.1)
    assert factor(0.25, 8.0, 10.0) == pytest.approx(0.95)


def test_the_forecast_never_moves_more_than_a_fifth() -> None:
    assert factor(0.5, 100.0, 10.0) == 1.2
    assert factor(0.5, 0.0, 10.0) == 0.8


def test_nothing_moves_without_a_share_or_a_guess() -> None:
    assert factor(0.0, 20.0, 10.0) == 1
    assert factor(0.5, None, 10.0) == 1
    assert factor(0.5, 20.0, None) == 1
    assert factor(0.5, 20.0, 0.0) == 1
    assert factor(0.5, -3.0, 10.0) == 1


def test_an_answer_that_is_not_a_number_moves_nothing() -> None:
    assert factor(0.5, float("nan"), 10.0) == 1
    assert factor(0.5, float("inf"), 10.0) == 1
    assert factor(0.5, 20.0, float("nan")) == 1
