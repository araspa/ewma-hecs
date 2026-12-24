# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A comparison pays for its own AI requests and for nobody else's."""

from datetime import date

from custom_components.hecs.core.ai_usage import AIUsage


def test_ai_03_requests_made_before_the_comparison_are_left_out():
    """The fees of an earlier model stay in the allowance and leave the comparison."""
    meter = AIUsage()
    # The old model: two forecasts at 0.30 and this morning's note at 0.20.
    assert meter.reserve(date(2026, 6, 10), "forecast", {"ai_call_cost": 0.3})
    assert meter.reserve(date(2026, 6, 11), "forecast", {"ai_call_cost": 0.3})
    assert meter.reserve(date(2026, 6, 12), "review", {"ai_call_cost": 0.2})
    earlier = meter.latest()
    assert earlier == {"forecast": "2026-06-11", "review": "2026-06-12"}
    # The new model, from the evening of the same day: two forecasts and a note.
    assert meter.reserve(date(2026, 6, 12), "forecast", {"ai_call_cost": 0.05})
    assert meter.reserve(date(2026, 6, 13), "review", {"ai_call_cost": 0.02})
    assert meter.reserve(date(2026, 6, 13), "forecast", {"ai_call_cost": 0.05})
    today = date(2026, 6, 15)
    # 0.30 + 0.30 + 0.20 + 0.05 + 0.02 + 0.05 is 0.92. The new model's part is 0.12.
    assert meter.comparison_cost(today, 30) == 0.92
    assert meter.comparison_cost(today, 30, earlier) == 0.12
    assert meter.status(today, {})["calls"] == 6
    assert AIUsage().latest() == {}
