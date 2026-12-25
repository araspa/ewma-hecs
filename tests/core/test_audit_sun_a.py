# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sun that is not made while HECS stops the selling, on the rows of the plan."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import Limits, Slot, plan_battery

# No losses, so that every sum below can be done by hand.
STEADY = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
START = datetime(2026, 7, 1, 11, tzinfo=UTC)


@pytest.mark.parametrize(
    ("soc", "stopped", "out", "lost", "cost"),
    [
        # 6 kWh of sun, 1 kWh for the house, and a price of -0.10 for what goes out.
        # Full battery: 6 - 1 = 5 kWh are left. HECS holds the panels back by that.
        pytest.param(100, True, 0.0, 5.0, 0.0, id="stopped"),
        # Room for 2 kWh: 6 - 1 - 2 = 3 kWh are left.
        pytest.param(80, True, 0.0, 3.0, 0.0, id="stopped-with-some-room"),
        # Control: nothing stops the selling, so 5 kWh go out and cost 5 x 0.10.
        pytest.param(100, False, 5.0, 0.0, 0.50, id="control-paid-for"),
    ],
)
def test_lead_175_stopped_sun_is_not_shown_as_energy_out(
    soc: float, stopped: bool, out: float, lost: float, cost: float
) -> None:
    """While HECS stops the selling, spare sun is shown as not made, not as sold."""
    slot = Slot(START, 1.0, 6.0, 1.0, 0.30, -0.10, stopped=stopped)
    plan = plan_battery([slot], soc, STEADY, Limits(allow_export=True))
    (row,) = plan.slots
    assert row.grid_out == pytest.approx(out)
    assert row.lost == pytest.approx(lost)
    assert plan.lost == pytest.approx(lost)
    # The rows and the total tell the same story, and nothing is lost on the way.
    assert plan.cost == pytest.approx(cost)
    stored = row.soc / 100 * 10 - soc / 100 * 10
    assert row.pv - row.load == pytest.approx(row.grid_out + row.lost + stored)


@pytest.mark.parametrize(
    ("stopped", "to_grid"),
    [(True, False), pytest.param(False, True, id="control-paid-for")],
)
def test_lead_175_the_reason_does_not_promise_energy_to_the_grid(
    stopped: bool, to_grid: bool
) -> None:
    """The reason says that sun goes to the grid only when it can."""
    slot = Slot(START, 1.0, 6.0, 1.0, 0.30, -0.10, stopped=stopped)
    plan = plan_battery([slot], 100, STEADY, Limits())
    assert ("to go to the grid" in plan.reason) is to_grid
    assert ("curtail" in plan.reason) is stopped
