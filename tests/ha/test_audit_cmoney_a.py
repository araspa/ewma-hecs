# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the plan comparison shows, checked against sums worked by hand."""

from __future__ import annotations

from typing import Any

import pytest

from .common import FLAT, House, part
from .test_prices import remember


def offer(name: str, rate: float) -> Any:
    """A flat plan to compare with."""
    return part("plan", name, name, {**FLAT, "plan_name": name, "base_rate": rate})


# Ten days of 1 kW are 240 kWh, and each plan has 1.00 a day: 82.00 at 0.30,
# 58.00 at 0.20 and 70.00 at 0.25.
@pytest.mark.parametrize("second", ["Second", "Test plan"])
async def test_money_03_each_plan_is_shown_with_its_own_cost(
    house: House, second: str
) -> None:
    """Two plans with one name are both shown, and the saving is the true one."""
    await house.start({"plan": FLAT}, [offer(second, 0.20), offer("Third", 0.25)])
    remember(house, 10, None)
    answer = await house.call("hecs.compare_plans", days=11)
    assert answer
    costs = [p["cost"] for p in answer["plans"]]
    assert costs == [pytest.approx(58.0), pytest.approx(70.0), pytest.approx(82.0)]
    # The battery is worth less than 3.00 here, so each best case is near its cost.
    for plan in answer["plans"]:
        assert plan["battery_retimed_best_case"] == pytest.approx(plan["cost"], abs=3)
    house.hub.forget_bills()
    await house.tick()
    attrs = house.attributes("sensor", "cheapest_plan")
    assert len(attrs["last_30_days"]) == 3
    assert len(attrs["battery_retimed_best_case"]) == 3
    assert attrs["last_30_days"]["Test plan"] == pytest.approx(82.0, abs=0.5)
    assert attrs["switch_would_save"] == pytest.approx(24.0, abs=0.2)
