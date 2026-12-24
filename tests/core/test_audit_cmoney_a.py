# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plans that share a name, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.savings import compare_plans, retimed_costs
from custom_components.hecs.core.tariff import Tariff

START = int(datetime(2026, 5, 11, tzinfo=UTC).timestamp())
NO_BATTERY = BatterySpec(0, 0, 0)


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def bought(hour: int, price: float, kwh: float = 1.0) -> HourRow:
    """An hour in which the house bought all it used at one price."""
    return HourRow(
        ts=START + hour * 3600,
        load=kwh,
        grid_in=kwh,
        cost=kwh * price,
        seconds=3600,
    )


# 30 days of 1 kW are 720 kWh: 216.00 at 0.30, 144.00 at 0.20 and 180.00 at 0.25.
@pytest.mark.parametrize("second", ["Second", "My plan"])
def test_money_03_two_plans_with_one_name_keep_their_own_costs(second: str) -> None:
    """Each plan has its own cost and best case, also when two share a name."""
    own = Tariff("My plan", 0.30)
    plans = [own, Tariff(second, 0.20), Tariff("Third", 0.25)]
    rows = [bought(h, 0.30) for h in range(720)]
    best = retimed_costs(rows, plans, NO_BATTERY, Limits(), clock, own)
    assert sorted(c for c in best.values() if c is not None) == [
        pytest.approx(144.0),
        pytest.approx(180.0),
        pytest.approx(216.0),
    ]
    assert best["My plan"] == pytest.approx(216.0)
    costs = compare_plans(rows, plans, clock, own)
    assert dict(costs) == {name: pytest.approx(cost) for name, cost in best.items()}


def test_money_03_a_made_up_name_is_never_the_name_of_another_plan() -> None:
    """The name given to the second of two equal names is not already in use."""
    own = Tariff("A", 0.30)
    plans = [Tariff("A", 0.10), own, Tariff("A (2)", 0.20)]
    costs = compare_plans([bought(h, 0.30) for h in range(24)], plans, clock, own)
    # 24 kWh: 2.40 at 0.10, 4.80 at 0.20 and 7.20 at 0.30.
    assert costs == [
        ("A (3)", pytest.approx(2.4)),
        ("A (2)", pytest.approx(4.8)),
        ("A", pytest.approx(7.2)),
    ]
