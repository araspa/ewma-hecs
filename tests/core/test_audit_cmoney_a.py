# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plans that share a name, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.demand import DemandSpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.savings import (
    compare_plans,
    demand_charge,
    retimed_costs,
)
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


def test_money_11_one_free_hour_does_not_make_the_battery_free() -> None:
    """A full battery emptied for the best case is still paid for after a free hour.

    One free hour and 23 at 0.30 cost 6.90. The best case may use the 10 kWh in the
    battery and save 3.00, but then it ends 10 kWh lower, which is worth 3.00.
    """
    own = Tariff("My plan", 0.30)
    rows = [bought(0, 0.0), *(bought(h, 0.30) for h in range(1, 24))]
    for row in rows:
        row.soc = 100.0
        row.price_in = row.price_out = 0.0 if row.ts == START else None
    battery = BatterySpec(10, 5, 5, min_soc=0, round_trip=1.0)
    best = retimed_costs(rows, [own], battery, Limits(), clock, own, {START})
    assert best["My plan"] == pytest.approx(6.9)
    # Nothing was free here, so 24 x 0.30.
    best = retimed_costs(rows, [own], battery, Limits(), clock, own)
    assert best["My plan"] == pytest.approx(7.2)


# Hours of 1 kW from midnight on 11 May 2026, a window from 16:00 to 21:00 and
# 0.35 per kW per day. A peak of 5 kW costs 1.75 a day.
@pytest.mark.parametrize(
    ("hours", "peak", "charge"),
    [
        (48, 5.0, 3.5),
        (48, 1.0, 0.7),  # the peak is as high as the hours: 2 x 0.35
        (48, 0.8, None),  # an hour of 1 kW cannot fit under a peak of 0.8 kW
        (48, 0.0, None),
        (48, None, None),
        (10, 0.0, None),  # the window has not been on yet
        (10, 5.0, 1.75),  # a peak from earlier in the month
    ],
)
def test_money_02_a_demand_charge_needs_a_known_peak(
    hours: int, peak: float | None, charge: float | None
) -> None:
    """A month without a trustworthy peak has no demand charge that can be told."""
    rows = [bought(h, 0.20) for h in range(hours)]
    spec = DemandSpec(rate=0.35, start=16 * 60, end=21 * 60)
    found = demand_charge(rows, spec, {"2026-05": peak, "2026-04": 9.0}, clock)
    assert found == (None if charge is None else pytest.approx(charge))
