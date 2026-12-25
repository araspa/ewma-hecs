# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A plan cost of zero has no minus sign."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from .common import House
from .test_audit_wa_a import EV, MIDDAY, begin, bought
from .test_audit_wa_b import PERTH, TYPED, costs, look, perth  # noqa: F401

# ------------------------------------------------------------------- lead-187


@pytest.mark.usefixtures("perth")
@pytest.mark.parametrize(
    ("cost", "shown"),
    [
        pytest.param(-0.003, "0.00", id="below_zero_by_nothing"),
        pytest.param(-0.2, "-0.20", id="control_credit"),
    ],
)
async def test_lead_187_a_plan_cost_of_zero_has_no_minus_sign(
    hass: HomeAssistant,
    house: House,
    aioclient_mock: AiohttpClientMocker,
    cost: float,
    shown: str,
) -> None:
    """A cost that rounds to nothing is written 0.00, and a real credit keeps its sign."""
    await begin(hass, house, dict(TYPED), PERTH)
    await bought(house, "midday", 24)
    house.hub.data.plans = [(MIDDAY, cost), ("My power plan", 26.06), (EV, 30.0)]
    walk = await look(hass, house)
    assert costs(walk)[0] == [
        f"- {MIDDAY}: {shown} AUD",
        "- My power plan: 26.06 AUD (your plan now)",
        f"- {EV}: 30.00 AUD",
    ]
    assert house.written() == []
