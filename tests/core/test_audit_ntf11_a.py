# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The look back while sales are stopped."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.replay import replay
from custom_components.hecs.core.tariff import Tariff


@pytest.mark.parametrize(
    ("stops", "planned"), [(False, 0.50), (True, 0.0)], ids=["paid", "stopped"]
)
def test_lead_248_the_replay_counts_no_loss_for_stopped_sales(
    stops: bool, planned: float
) -> None:
    """The planned day of a look back pays nothing for a sale that HECS stops."""
    first = int(datetime(2026, 6, 9, tzinfo=UTC).timestamp())
    # A full battery, no use and 5 kWh of sun at noon at a selling price of -0.10.
    # The real house sold it and paid 5 x 0.10 = 0.50.
    rows = [
        HourRow(
            ts=first + hour * 3600,
            pv=5.0 if hour == 12 else 0.0,
            grid_out=5.0 if hour == 12 else 0.0,
            soc=100.0,
            seconds=3600.0,
            price_in=0.30,
            price_out=-0.10 if hour == 12 else 0.0,
        )
        for hour in range(24)
    ]
    # A version with no way to say that sales are stopped is asked without it.
    known = "sales_stop" in inspect.signature(replay).parameters
    result = replay(
        rows,
        Tariff("Live", 0.30, live=True),
        lambda ts: datetime.fromtimestamp(ts, UTC),
        BatterySpec(capacity=10.0, max_charge=5.0, max_discharge=5.0),
        Limits(),
        min_days=1,
        **({"sales_stop": stops} if known else {}),
    )
    assert result is not None
    assert result.actual == pytest.approx(0.50)  # what the meters say stays
    assert result.planned == pytest.approx(planned)
