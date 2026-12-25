# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money: the plan comparison when days have no readings."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.savings import compare_plans
from custom_components.hecs.core.tariff import Tariff

HOUR = 3600
START = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp())


def clock(ts: int) -> datetime:
    """Local time is UTC here."""
    return datetime.fromtimestamp(ts, UTC)


@pytest.mark.parametrize(
    ("first", "lost", "charges"),
    [
        # 30 days from noon touch 31 dates. One whole day without hours leaves
        # 696 hours, which is 29 days.
        pytest.param(12, {10}, 29, id="one-day-lost"),
        pytest.param(12, {10, 20}, 28, id="two-days-lost"),
        pytest.param(12, set(), 30, id="control-nothing-lost"),
        pytest.param(0, {10}, 29, id="control-from-midnight"),
    ],
)
def test_lead_154_a_day_without_hours_carries_no_supply_charge(
    first: int, lost: set[int], charges: int
) -> None:
    """A lost day takes its charge along, also when the days begin at noon."""
    rows = [
        HourRow(ts=START + hour * HOUR, seconds=3600.0)
        for hour in range(first, first + 30 * 24)
        if hour // 24 not in lost
    ]
    assert len(rows) == charges * 24
    plan = Tariff("Supply only", 0.0, supply_per_day=1.0)
    assert compare_plans(rows, [plan], clock) == [
        ("Supply only", pytest.approx(float(charges)))
    ]
