# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Simulated days when HECS stops selling at a price below zero."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core import forecast_trial as trial
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.hindsight import look_back
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits, Slot

START = datetime(2026, 2, 1, tzinfo=UTC)
SPEC = BatterySpec(10, 5, 5, round_trip=1)
LIMITS = Limits()
SUN = 5.0


def _day(sell: float, *, stopped: bool = False) -> list[Slot]:
    """5 kWh of sun at noon and no use. The battery is full, so there is no room."""
    return [
        Slot(
            START + timedelta(hours=hour),
            1.0,
            SUN if hour == 12 else 0.0,
            0.0,
            0.30,
            sell if hour == 12 else 0.0,
            stopped=stopped and hour == 12,
        )
        for hour in range(24)
    ]


def _rows(sold: float = 0.0) -> list[HourRow]:
    """The same day as measured, with this much sold at noon."""
    return [
        HourRow(
            int(slot.start.timestamp()),
            pv=slot.pv,
            load=slot.load,
            grid_out=sold if slot.pv else 0.0,
            seconds=3600,
            soc=100.0,
        )
        for slot in _day(0.0)
    ]


@pytest.mark.parametrize(
    ("sell", "sales_stop", "cost"),
    [
        # HECS stops the selling, so the 5 kWh are not made and cost nothing.
        pytest.param(-0.10, True, 0.0, id="stopped"),
        # Control: nobody stops it, so 5 kWh x 0.10 are really paid.
        pytest.param(-0.10, False, 0.50, id="not-stopped"),
        # Control: a price above zero is earned, 5 kWh x 0.03, and never stopped.
        pytest.param(0.03, True, -0.15, id="above-zero"),
    ],
)
def test_lead_232_the_forecast_trial_counts_no_loss_for_stopped_sales(
    sell: float, sales_stop: bool, cost: float
) -> None:
    """Sun that HECS does not sell costs nothing, in both simulated days."""
    saved = trial.capture(_day(sell), START, SPEC, LIMITS, 100)
    assert saved is not None
    result = trial.evaluate(saved, SUN, 0, _rows(), sales_stop=sales_stop)
    assert result is not None
    assert (result.local_cost, result.ai_cost) == pytest.approx((cost, cost))
    assert (result.local_end_kwh, result.ai_end_kwh) == (10, 10)


def test_lead_232_a_sale_that_was_really_made_stays_in_the_bill() -> None:
    """On a marked day only the simulated ways stop selling, not the measured one.

    5 kWh x 0.10 were paid. Without the sale the day costs nothing, planned or not.
    """
    look = look_back(
        "2026-02-01", _rows(SUN), _day(-0.10, stopped=True), [], 100, SPEC, LIMITS
    )
    assert look is not None
    assert (look.paid, look.simple, look.perfect) == (0.50, 0.0, 0.0)


def test_lead_232_a_day_with_stopped_sales_wins_nothing_by_planning() -> None:
    """Nothing was sold and nothing could be won, so there is no score, not 100."""
    look = look_back(
        "2026-02-01", _rows(), _day(-0.10, stopped=True), [], 100, SPEC, LIMITS
    )
    assert look is not None
    assert (look.paid, look.simple, look.perfect) == (0.0, 0.0, 0.0)
    assert look.score is None
