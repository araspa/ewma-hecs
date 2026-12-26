# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What sun and battery saved in an hour with two prices, checked by hand."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.savings import bill
from custom_components.hecs.core.tariff import Tariff, Window

# The hour from 20:00. A kWh costs 0.50 until 20:30 and 0.20 after it: 0.35 on average.
START = int(datetime(2026, 6, 10, 20, tzinfo=UTC).timestamp())
PLAN = Tariff("Peaky", 0.20, [Window("Peak", 0.50, 15 * 60, 20 * 60 + 30)])


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def hour(load: float, cost: float, **more: float) -> HourRow:
    """An hour of this house, with all power from the grid if nothing else is said."""
    return HourRow(ts=START, load=load, cost=cost, **{"grid_in": load, **more})


@pytest.mark.parametrize("live", [False, True], ids=["fixed", "live"])
@pytest.mark.parametrize(
    "cost",
    [
        pytest.param(0.94, id="most-while-dear"),  # 1.8 x 0.50 + 0.2 x 0.20
        pytest.param(0.46, id="most-while-cheap"),  # 0.2 x 0.50 + 1.8 x 0.20
        pytest.param(0.70, id="control-even"),  # 1.0 x 0.50 + 1.0 x 0.20
    ],
)
def test_lead_172_a_house_on_the_grid_alone_saves_nothing(
    live: bool, cost: float
) -> None:
    """Without sun and without a battery nothing is saved and nothing is lost."""
    row = hour(2.0, cost)
    plan = PLAN
    if live:  # a live hour keeps the average price
        row.price_in, row.price_out = 0.35, 0.0
        plan = Tariff("Live", 0.30, live=True)
    found = bill([row], plan, clock)
    assert found.actual == pytest.approx(cost)
    assert found.saved_total == pytest.approx(0.0)
    assert found.saved_battery == pytest.approx(0.0)


def test_lead_172_holds_for_an_hour_measured_and_saved_by_the_ledger() -> None:
    """The same rule for an hour that was read minute by minute and stored."""
    ledger = Ledger()
    for minute in range(61):
        kw = 3.6 if minute < 30 else 0.4
        ledger.add(
            Snapshot(
                ts=START + minute * 60,
                pv=0.0,
                load=kw,
                grid_in=kw,
                grid_out=0.0,
                price_in=0.50 if minute < 30 else 0.20,
            )
        )
    stored = Ledger()
    stored.load(ledger.dump())
    found = bill([stored.rows[START]], PLAN, clock)
    # About 1.8 x 0.50 + 0.2 x 0.20. The step down takes a minute.
    assert found.actual == pytest.approx(0.94, abs=0.03)
    assert found.saved_total == pytest.approx(0.0, abs=0.001)


def test_lead_172_a_little_sun_saves_what_it_gave() -> None:
    """Sun that gave 0.2 kWh saved the price of 0.2 kWh, and cost nothing."""
    # 1.8 kWh bought at 0.50 is 0.90. The 0.2 kWh of sun would have cost between
    # 0.2 x 0.20 = 0.04 and 0.2 x 0.50 = 0.10.
    found = bill([hour(2.0, 0.90, grid_in=1.8, pv=0.2)], PLAN, clock)
    assert 0.04 - 1e-9 <= found.saved_total <= 0.10 + 1e-9


@pytest.mark.parametrize(
    ("row", "saved"),
    [
        # 1 kW of sun ran half the house all hour: 1 kWh at 0.35 on average.
        # Bought: 0.5 x 0.50 + 0.5 x 0.20 = 0.35.
        pytest.param(hour(2.0, 0.35, grid_in=1.0, pv=1.0), 0.35, id="even-sun"),
        # The house uses 1 kW: 0.5 x 0.50 + 0.5 x 0.20 = 0.35. The battery takes 3 kWh
        # for 3 x 0.20 = 0.60 in the cheap half hour. That is paid now, for later.
        pytest.param(
            hour(1.0, 0.95, grid_in=4.0, batt_in=3.0), -0.60, id="battery-filled"
        ),
    ],
)
def test_lead_172_controls_that_were_right_before(row: HourRow, saved: float) -> None:
    """Sun and battery are still worth the price of what they gave and took."""
    assert bill([row], PLAN, clock).saved_total == pytest.approx(saved)
