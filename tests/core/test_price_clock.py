# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Tariff events are intervals in real time, even as local clocks move."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger
from custom_components.hecs.core.tariff import Tariff, Window


def test_only_the_second_occurrence_is_free() -> None:
    zone = ZoneInfo("America/New_York")
    first = datetime(2026, 11, 1, 1, tzinfo=zone)
    second = first.replace(fold=1)
    end = first.replace(hour=2)
    plan = Tariff("Clock", 0.30, events=[(second, end, 0.0)])
    assert plan.import_rate(first) == 0.30
    assert plan.import_rate(second) == 0
    assert not plan.keep_price(first)
    assert plan.keep_price(second)
    assert plan.period_name(first) == "Base rate"
    assert plan.period_name(second) == "Event"
    assert plan.import_over(first, end) == pytest.approx(0.15)
    assert plan.next_change(first).timestamp() == second.timestamp()


def test_a_repeated_export_interval_and_a_recurring_window_are_different() -> None:
    zone = ZoneInfo("America/New_York")
    first = datetime(2026, 11, 1, 1, tzinfo=zone)
    second = first.replace(fold=1)
    end = first.replace(hour=2)
    plan = Tariff(
        "Clock",
        0.30,
        export_windows=[Window("Daily", 0.20, 60, 120)],
        dynamic_export=[(first, second, 0.60)],
    )
    assert plan.export_price(first) == 0.60
    assert plan.export_price(second) == 0.20
    assert plan.export_over(first, end) == pytest.approx(0.40)


def test_keep_price_matches_the_ledger_hour_in_a_half_hour_zone() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    zone = ZoneInfo("Asia/Kolkata")
    # The event runs from 05:40 to 05:50 locally, within the 05:30-06:30 row.
    offer = (start + timedelta(minutes=10), start + timedelta(minutes=20), 0.0)
    plan = Tariff("Clock", 0.30, events=[offer])
    assert not plan.keep_price((start - timedelta(minutes=1)).astimezone(zone))
    assert plan.keep_price((start + timedelta(minutes=45)).astimezone(zone))


@pytest.mark.parametrize(
    ("column", "bad"),
    [
        (0, float("inf")),
        (0, 10**400),
        (1, float("nan")),
        (2, 10**400),
        (11, -2.0),
        (11, 3601.0),
        (14, 200.0),
        (16, float("-inf")),
    ],
)
def test_one_broken_hour_cannot_hide_or_poison_its_neighbour(
    column: int, bad: float
) -> None:
    good = HourRow(0, seconds=3600, price_in=-0.05, cost=-0.10, t_out=-3)
    damaged = HourRow(3600, seconds=3600).dump()
    damaged[column] = bad
    ledger = Ledger()
    ledger.load([damaged, good.dump()])
    assert ledger.rows == {0: good}
