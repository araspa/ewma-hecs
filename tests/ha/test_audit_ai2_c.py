# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit batch ai2_c: the figures of the AI comparison as people read them."""

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from .common import House


@pytest.mark.parametrize(
    ("ai_error", "saved", "percent", "money"),
    [
        # Local error 2. AI error 2.0005 is 0.025% higher, which rounds to nothing.
        # A cost difference of a thousandth of a cent rounds to nothing too.
        pytest.param(
            2.0005,
            -0.00001,
            "0.0",
            "0.0",
            id="tiny_loss",
        ),
        # Controls: a real loss keeps its sign. 2.5 against 2 is 25% higher.
        pytest.param(2.5, -0.5, "-25.0", "-0.5", id="real_loss"),
        pytest.param(1.5, 0.5, "25.0", "0.5", id="real_gain"),
    ],
)
async def test_cardsplan_04_a_difference_of_zero_has_no_minus_sign(
    house: House, ai_error: float, saved: float, percent: str, money: str
) -> None:
    """A difference that rounds to zero is shown as 0, never as a loss of -0."""
    await house.start({"ai_task": "ai_task.test", "ai_free": True})
    hub = house.hub
    day = dt_util.now().date() - timedelta(days=1)
    assert hub.ai_usage.reserve(day - timedelta(days=1), "forecast", {"ai_free": True})
    hub.record_ai_result(
        day.isoformat(),
        {
            "solar": 10.0 - ai_error,
            "own_solar": 8.0,
            "load": 20.0 - ai_error,
            "own_load": 18.0,
        },
        10.0,
        20.0,
    )
    hub.comparison.results[day.isoformat()]["saved"] = saved
    state = hub.comparison.status()
    assert str(state["gross_modelled_saving"]) == money
    assert str(state["estimated_net_saving"]) == money
    assert str(state["solar_error_change_pct"]) == percent
    assert str(state["load_error_change_pct"]) == percent
