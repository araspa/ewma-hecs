# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the questions to HECS answer, checked against sums worked by hand."""

from __future__ import annotations

import pytest

from .common import FLAT, House, at
from .test_audit_cmoney_a import BARE, measured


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
