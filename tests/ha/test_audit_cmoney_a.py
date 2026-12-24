# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the plan comparison shows, checked against sums worked by hand."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import Ledger, Snapshot

from .common import FLAT, House, at, part
from .test_prices import LIVE, PRICE, remember

BARE = {"has_battery": False, "has_solar": False}


def offer(name: str, rate: float) -> Any:
    """A flat plan to compare with."""
    return part("plan", name, name, {**FLAT, "plan_name": name, "base_rate": rate})


async def compared(house: House, days: int) -> dict[str, dict[str, Any]]:
    """The answer of the action, by plan."""
    answer = await house.call("hecs.compare_plans", days=days)
    assert answer
    return {p["plan"]: p for p in answer["plans"]}


def measured(
    house: House,
    start: datetime,
    hours: int,
    price: float,
    *,
    kw: float = 1.0,
    kept: bool = False,
    live: bool = False,
) -> None:
    """Hours of buying, read minute by minute as the ledger does it."""
    ledger = Ledger()
    for minute in range(hours * 60 + 1):
        ledger.add(
            Snapshot(
                ts=start.timestamp() + minute * 60,
                pv=0.0,
                load=kw,
                grid_in=kw,
                grid_out=0.0,
                price_in=price,
                keep_price=kept,
                live_price=live,
            )
        )
    house.hub.ledger.rows.update(ledger.rows)
    house.hub.ledger.kept_s.update(ledger.kept_s)
    house.hub.ledger.live_s.update(ledger.live_s)


# 9 June: 21 hours of 1 kW at 0.30 are 6.30. Three hours of 5 kW are 15 kWh.
# Free, they cost nothing: 6.30 + 1.00 = 7.30. At 0.30 they add 4.50: 11.80.
# On the offer, 36 kWh x 0.25 + 1.00 = 10.00 in both cases.
@pytest.mark.parametrize(
    ("free", "own", "state"), [(True, 7.30, "Test plan"), (False, 11.80, "Offer")]
)
@pytest.mark.parametrize("battery", [False, True])
async def test_money_11_a_free_session_is_free_on_the_own_plan(
    house: House, battery: bool, free: bool, own: float, state: str
) -> None:
    """The own plan costs what was paid in the hours of a special price."""
    bare = {} if battery else BARE
    await house.start({**bare, "plan": FLAT}, [offer("Offer", 0.25)])
    measured(house, at("2026-06-09T00:00"), 11, 0.30)
    measured(house, at("2026-06-09T11:00"), 3, 0.0 if free else 0.30, kw=5.0, kept=free)
    measured(house, at("2026-06-09T14:00"), 10, 0.30)
    shown = await compared(house, 7)
    assert shown["Offer"]["cost"] == pytest.approx(10.0)
    assert shown["Test plan"]["cost"] == pytest.approx(own)
    if battery:
        for plan in shown.values():
            assert plan["battery_retimed_best_case"] <= plan["cost"]
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == state


async def test_money_11_an_old_live_price_is_no_special_price(house: House) -> None:
    """A fixed plan is not priced from hours of the live plan before it."""
    await house.start({**BARE, "plan": FLAT}, [offer("Offer", 0.25)])
    measured(house, at("2026-06-09T00:00"), 24, 0.05, kept=True, live=True)
    # 24 x 0.30 + 1.00 = 8.20 on the plan of now, not 24 x 0.05 + 1.00 = 2.20.
    assert (await compared(house, 7))["Test plan"]["cost"] == pytest.approx(8.2)


# Hours before the switch: a special price of 0.00 on the old fixed plan.
# Hours after it: a live price of 0.10. 30 hours carry 2 daily charges, 24 one.
@pytest.mark.parametrize(
    ("special", "live", "cost"),
    [
        (0, 30, 5.0),  # control: 30 x 0.10 + 2.00
        (30, 0, None),  # no live price was ever seen
        (30, 24, 3.4),  # 24 x 0.10 + 1.00: only the live hours
    ],
)
async def test_lead_18_a_live_plan_is_priced_from_live_hours_only(
    hass: HomeAssistant, house: House, special: int, live: int, cost: float | None
) -> None:
    """An hour with a special price on the plan before is not a live price."""
    hass.states.async_set(PRICE, "0.12")
    await house.start({**BARE, "plan": LIVE}, [offer("Offer", 0.25)])
    if special:
        measured(house, at("2026-06-07T12:00"), special, 0.0, kept=True)
    if live:
        measured(house, at("2026-06-08T18:00"), live, 0.10, kept=True, live=True)
    shown = await compared(house, 7)
    assert shown["Offer"]["comparable"] is True
    assert shown["Live plan"]["comparable"] is (cost is not None)
    if cost is not None:
        assert shown["Live plan"]["cost"] == pytest.approx(cost)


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
