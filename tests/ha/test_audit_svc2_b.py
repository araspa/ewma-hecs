# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the questions to HECS answer, checked against sums worked by hand."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import FLAT, House, at
from .test_audit_cmoney_a import BARE, DEMAND, compared, measured, offer
from .test_prices import LIVE, PRICE, remember

UNKNOWN_DEMAND = "The demand charge of your own plan is not known for all of these days"


# 3 to 9 June are 168 hours. 165 of them buy 1 kW at 0.30: 49.50.
# The other three buy 5 kW, 15 kWh in all. Free they add nothing, at 0.30 they add
# 4.50. The daily charge is not in this answer.
@pytest.mark.parametrize(("free", "cost"), [(True, 49.5), (False, 54.0)])
@pytest.mark.parametrize("battery", [False, True])
async def test_lead_53_a_free_session_is_free_in_the_what_if_answer(
    house: House, battery: bool, free: bool, cost: float
) -> None:
    """A replay of past days uses the special price that was paid at the time."""
    bare = {} if battery else BARE
    await house.start({**bare, "plan": FLAT})
    measured(house, at("2026-06-03T00:00"), 83, 0.30)
    measured(house, at("2026-06-06T11:00"), 3, 0.0 if free else 0.30, kw=5.0, kept=free)
    measured(house, at("2026-06-06T14:00"), 82, 0.30)
    answer = await house.call("hecs.what_if", days=8)
    assert answer
    assert answer["days"] == 7.0
    # Without sun, plain self-use never charges the battery.
    assert answer["self_use_cost"] == pytest.approx(cost)
    if battery and free:  # the plan fills the battery for nothing
        assert answer["simulated_cost"] < 49.0
    else:  # one flat price: nothing to gain
        assert answer["simulated_cost"] == pytest.approx(cost, abs=0.01)
    assert house.written() == []


async def test_lead_53_an_old_live_price_is_no_special_price(house: House) -> None:
    """A fixed plan is not replayed at the prices of the live plan before it."""
    await house.start({**BARE, "plan": FLAT})
    measured(house, at("2026-06-03T00:00"), 168, 0.05, kept=True, live=True)
    answer = await house.call("hecs.what_if", days=8)
    assert answer
    # 168 x 0.30 on the plan of now, not 168 x 0.05 = 8.40.
    assert answer["self_use_cost"] == pytest.approx(50.4)


CHARGE = {k: v for k, v in DEMAND.items() if k.startswith("demand_")}


@pytest.mark.parametrize(
    ("plan", "peak", "note"),
    [
        pytest.param(DEMAND, None, UNKNOWN_DEMAND, id="may-not-measured"),
        pytest.param(
            {**DEMAND, "demand_keep_under": "lots"}, 5.0, UNKNOWN_DEMAND, id="bad"
        ),
        pytest.param(DEMAND, 5.0, None, id="control-known"),
        pytest.param(FLAT, None, None, id="control-no-charge"),
        # Its live prices were never seen, which can be the reason too.
        pytest.param({**LIVE, **CHARGE}, 5.0, None, id="control-live"),
    ],
)
async def test_money_02_the_answer_says_why_the_own_plan_has_no_cost(
    hass: HomeAssistant,
    house: House,
    plan: dict[str, Any],
    peak: float | None,
    note: str | None,
) -> None:
    """When its demand charge is why the own plan has no cost, the answer says so."""
    hass.states.async_set(PRICE, "0.12")
    await house.start({**BARE, "plan": plan}, [offer("Offer", 0.22)])
    foresight = house.hub.foresight
    if peak is not None:
        foresight.last_month = {"month": "2026-05", "kw": peak, "cost": 0.0}
    if foresight.demand is not None:
        foresight.demand.load({"month": "2026-06", "peak": 5.0})
    remember(house, 30, None)
    shown = await compared(house, 31)
    own = shown[plan["plan_name"]]
    if note is None:
        assert "note" not in own
    else:
        assert own["cost"] is None
        assert own.get("note") == note
    assert "note" not in shown["Offer"]
