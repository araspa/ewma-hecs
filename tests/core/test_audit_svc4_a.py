# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a replayed day costs in a home where HECS stops selling below zero."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.savings import compare_plans, retimed_costs, what_if
from custom_components.hecs.core.tariff import Tariff, Window

# No losses, so that every sum below can be done by hand.
STEADY = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
NONE = BatterySpec(capacity=0, max_charge=5, max_discharge=5, round_trip=1.0)
MAY_SELL = Limits(allow_export=True, wear=0.05)


def clock(ts: int) -> datetime:
    """Local time is UTC here."""
    return datetime.fromtimestamp(ts, UTC)


def noon(sell: float | None = None) -> list[HourRow]:
    """Two hours with a full battery and no use: no sun, then 5 kWh of sun at 12:00.

    `sell` is the live price that 12:00 kept. That sun was sold, and paid for.
    """
    start = int(datetime(2026, 7, 1, 11, tzinfo=UTC).timestamp())
    first = HourRow(ts=start, soc=100.0, seconds=3600)
    second = HourRow(ts=start + 3600, pv=5.0, grid_out=5.0, soc=100.0, seconds=3600)
    if sell is not None:
        first.price_in, first.price_out = 0.30, 0.02
        second.price_in, second.price_out = 0.30, sell
        second.credit = 5.0 * sell
    return [first, second]


def plan(early: float) -> Tariff:
    """Buying costs 0.30. Selling pays `early`, and costs 0.10 from 12:00 to 13:00."""
    loss = Window("Loss", -0.10, 720, 780)
    return Tariff("Own", 0.30, export_rate=early, export_windows=[loss])


@pytest.mark.parametrize(
    ("spec", "early", "stops", "self_use", "best"),
    [
        # The sun of 12:00 finds a full battery. Sold, it costs 5 x 0.10 = 0.50. With
        # the selling stopped it costs nothing, and nothing has to make room for it.
        pytest.param(STEADY, 0.02, True, 0.0, 0.0, id="stopped"),
        # Paid for as metered, 5 kWh sold at 11:00 make room: 5 x 0.02 = 0.10 earned.
        pytest.param(STEADY, 0.02, False, 0.50, -0.10, id="control-paid-for"),
        # A good price at 11:00 is taken with or without the stop: 5 x 0.20 = 1.00.
        pytest.param(STEADY, 0.20, True, 0.0, -1.00, id="stopped-good-price-first"),
        pytest.param(STEADY, 0.20, False, 0.50, -1.00, id="control-good-price-first"),
        # Without a battery there is only the sun of 12:00.
        pytest.param(NONE, 0.02, True, 0.0, 0.0, id="stopped-no-battery"),
        pytest.param(NONE, 0.02, False, 0.50, 0.50, id="control-no-battery"),
    ],
)
def test_lead_176_a_replay_counts_a_price_below_zero_as_the_plan_does(
    spec: BatterySpec, early: float, stops: bool, self_use: float, best: float
) -> None:
    """While HECS stops the selling, sun at a price below zero costs nothing."""
    found = what_if(noon(), plan(early), spec, MAY_SELL, clock, sales_stop=stops)
    assert found == (pytest.approx(self_use), pytest.approx(best))


@pytest.mark.parametrize(
    ("stops", "best"),
    [
        # The daily charge of 1.00, and nothing for the sun.
        pytest.param(True, 1.00, id="stopped"),
        # 1.00 less the 0.10 that the early sale earns.
        pytest.param(False, 0.90, id="control-paid-for"),
    ],
)
def test_lead_176_only_the_best_case_changes_and_never_what_was_paid(
    stops: bool, best: float
) -> None:
    """The sun that was sold at a loss stays on the bill of a live plan as it was."""
    own = Tariff("Own", 0.30, supply_per_day=1.0, live=True)
    rows = noon(sell=-0.10)
    found = retimed_costs(
        rows, [own], STEADY, MAY_SELL, clock, own=own, sales_stop=stops
    )
    assert found == {"Own": pytest.approx(best)}
    # 1.00 for the day, and 5 x 0.10 that the meter really counted.
    assert compare_plans(rows, [own], clock, own=own) == [("Own", pytest.approx(1.50))]
