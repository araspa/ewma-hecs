# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Demand charges, bills and published plans, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.bill import read_plan
from custom_components.hecs.core.cdr import Parsed, to_plan
from custom_components.hecs.core.demand import DemandSpec, DemandTracker
from custom_components.hecs.prices import build_tariff

START = datetime(2026, 6, 10, 16, 0, tzinfo=UTC)
WEEK = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def evening() -> DemandTracker:
    """A charge of 0.35 per kW per day on the highest half hour, 16:00 to 21:00."""
    return DemandTracker(DemandSpec(rate=0.35, start=16 * 60, end=21 * 60))


def read(tracker: DemandTracker, seconds: int, kw: float | None) -> None:
    """One reading of the grid meter, this long after the window opens."""
    local = START + timedelta(seconds=seconds)
    tracker.update(local.timestamp(), local, kw)


def half_hour(tracker: DemandTracker, missing: range) -> None:
    """A steady 5 kW, read every 30 seconds, with no reading at some of them."""
    for second in range(0, 1800, 30):
        read(tracker, second, None if second in missing else 5.0)
    read(tracker, 1800, 5.0)


# ---------------------------------------------------------- the demand charge


# money-05: 5 kW all the time is 5 kW on average: 5 x 0.35 x 30 days = 52.50.
@pytest.mark.parametrize("missing", [range(0), range(600, 690), range(600, 780)])
def test_money_05_missing_minutes_are_not_zero_power(missing: range) -> None:
    """Minutes without a reading do not pull the month's highest half hour down."""
    tracker = evening()
    half_hour(tracker, missing)
    assert tracker.peak == pytest.approx(5.0)
    assert tracker.cost(30) == pytest.approx(52.50)


def test_money_05_an_hour_mostly_unread_still_does_not_count() -> None:
    """A half hour with more than a tenth of it unread sets no peak."""
    tracker = evening()
    half_hour(tracker, range(600, 900))
    assert tracker.peak == 0.0


# 15 minutes at 1.5 kW were read, 10 were not, and 5 are left. The aim is 2 kW, so
# the 20 known minutes hold 2 x 20/60 = 0.6667 kWh. 0.375 is used. The 0.2917 left
# over 5 minutes is 3.5 kW. Counting the 10 unread minutes as nothing gives 7.5 kW.
def test_money_05_room_left_does_not_grow_with_unread_minutes() -> None:
    """Time without a reading is not room a car may use."""
    tracker = evening()
    for second in range(0, 900, 30):
        read(tracker, second, 1.5)
    read(tracker, 900, None)
    read(tracker, 1500, 1.5)
    assert tracker.headroom == pytest.approx(3.5)
    # 1.5 kW before and 1.5 kW now is 1.5 kW, not 1.0.
    assert tracker.projected == pytest.approx(1.5)


def test_money_05_room_left_with_every_minute_read() -> None:
    """Control: 25 minutes at 1.5 kW leave (1 - 0.625) / (5/60) = 4.5 kW."""
    tracker = evening()
    for second in range(0, 1530, 30):
        read(tracker, second, 1.5)
    assert tracker.headroom == pytest.approx(4.5)


@pytest.mark.parametrize(("then", "held"), [(None, True), (0.0, False), (5.0, True)])
def test_money_05_the_guard_does_not_let_go_on_an_unknown_reading(
    then: float | None, held: bool
) -> None:
    """A meter that went away is not proof that the house stopped buying."""
    tracker = evening()
    read(tracker, 0, 5.0)
    read(tracker, 30, 5.0)
    assert tracker.guard
    for second in (60, 90, 120):
        read(tracker, second, then)
    assert tracker.guard is held


# ------------------------------------------------------------ prices on a bill


def on_the_bill(base: float, *periods: dict[str, Any], sold: float = 0) -> Any:
    """What HECS charges and pays once an AI has read these prices."""
    plan = read_plan({"base_rate": base, "export_rate": sold, "periods": list(periods)})
    assert plan is not None
    return build_tariff(plan)


WEEKEND = {"name": "Weekend", "rate": 0.20, "start": "00:00", "days": "weekends"}
PEAK = {"name": "Peak", "rate": 0.55, "start": "15:00", "end": "21:00"}
SATURDAY = datetime(2026, 6, 13, 10, 0, tzinfo=UTC)
MONDAY = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize("end", ["23:59", "24:00", "00:00"])
def test_money_08_a_price_for_the_whole_weekend_is_kept(end: str) -> None:
    """A price from midnight to midnight is a price for the whole day."""
    plan = on_the_bill(0.40, WEEKEND | {"end": end}, PEAK | {"days": "weekdays"})
    assert plan.import_rate(SATURDAY) == 0.20
    assert plan.import_rate(SATURDAY.replace(hour=16)) == 0.20
    assert plan.import_rate(MONDAY) == 0.40
    assert plan.import_rate(MONDAY.replace(hour=16)) == 0.55


def test_money_08_a_price_for_every_hour_does_not_hide_the_timed_ones() -> None:
    """The price for a set time beats a price for all hours, in any order."""
    always = {"name": "Anytime", "rate": 0.30, "start": "00:00", "end": "24:00"}
    sell = {"name": "Solar", "rate": 0.05, "direction": "export"}
    plan = on_the_bill(0.30, always, PEAK, sell | {"start": "00:00", "end": "24:00"})
    assert plan.import_rate(MONDAY) == 0.30
    assert plan.import_rate(MONDAY.replace(hour=16)) == 0.55
    assert plan.export_price(MONDAY) == 0.05
