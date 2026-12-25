# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a number that is not known stays unknown. It never turns into nought."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from custom_components.hecs.core.bill import read_plan
from custom_components.hecs.core.demand import DemandSpec, DemandTracker
from custom_components.hecs.core.health import balance_error
from custom_components.hecs.core.ledger import HourRow

FROM = datetime(2026, 12, 1, 15, tzinfo=timezone(timedelta(hours=8)))


def _half_hour(second_half: float | None) -> DemandTracker:
    """15 minutes at 6 kW, then 15 minutes of something else, read every 30 s."""
    tracker = DemandTracker(DemandSpec(rate=0.5, start=15 * 60, end=21 * 60))
    for index in range(61):
        local = FROM + timedelta(seconds=30 * index)
        tracker.update(local.timestamp(), local, 6.0 if index < 30 else second_half)
    return tracker


@pytest.mark.parametrize("unknown", [None, float("nan"), float("inf")])
def test_tests_05_a_half_hour_with_unknown_readings_sets_no_peak(
    unknown: float | None,
) -> None:
    """Half a block without a reading leaves the peak unknown, not half as high."""
    tracker = _half_hour(unknown)
    # Read as nought it would be a whole block of (6 + 0) / 2 = 3 kW.
    assert tracker.measured_peak is None
    assert tracker.peak == 0.0


def test_tests_05_control_a_half_hour_that_really_used_nothing_counts() -> None:
    """15 minutes at 6 kW and 15 at a measured 0 kW are a peak of 3 kW."""
    assert _half_hour(0.0).measured_peak == pytest.approx(3.0)


@pytest.mark.parametrize(
    "given",
    [
        {},  # no price at all
        {"rate": None},
        {"rate": True},
        {"rate": "ask us"},
        {"rate": [0.2]},
        {"rate": float("nan")},
        {"rate": 99999},
    ],
)
def test_tests_05_a_bill_period_without_a_price_is_left_out(
    given: dict[str, Any],
) -> None:
    """A period whose price cannot be read is no free power."""
    night = {"name": "Night", "start": "00:00", "end": "06:00", **given}
    peak = {"name": "Peak", "start": "15:00", "end": "21:00", "rate": 0.5}
    plan = read_plan({"base_rate": 0.3, "periods": [night, peak]})
    assert plan is not None
    assert [(w["name"], w["rate"]) for w in plan["windows"]] == [("Peak", 0.5)]


def test_tests_05_control_a_bill_period_that_is_free_is_kept() -> None:
    """A price of 0 on the bill is a price."""
    night = {"name": "Night", "start": "00:00", "end": "06:00", "rate": 0}
    plan = read_plan({"base_rate": 0.3, "periods": [night]})
    assert plan is not None
    assert [(w["name"], w["rate"]) for w in plan["windows"]] == [("Night", 0.0)]


def _hours(count: int, came_in: float, went_out: float) -> list[HourRow]:
    return [
        HourRow(ts=hour * 3600, pv=came_in, load=went_out, seconds=3600)
        for hour in range(count)
    ]


@pytest.mark.parametrize(
    "rows",
    [
        _hours(12, 0.1, 0.05),  # 1.2 kWh in and 0.6 kWh out
        _hours(12, 0.0, 0.0),
        _hours(11, 0.2, 0.1),  # an hour short
    ],
)
def test_tests_05_too_little_energy_gives_no_balance(rows: list[HourRow]) -> None:
    """Meters that hardly counted are not called right. Nothing is said of them."""
    assert balance_error(rows) is None


def test_tests_05_control_enough_energy_gives_the_balance() -> None:
    """2.4 kWh in and 1.2 kWh out leaves half of it unexplained."""
    assert balance_error(_hours(12, 0.2, 0.1)) == pytest.approx(0.5)
