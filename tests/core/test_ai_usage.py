# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Scheduled AI calls share one budget, even after a restart or source swap."""

import json
from datetime import date, timedelta

import pytest

from custom_components.hecs.core.ai_usage import AIUsage

END = date(2026, 12, 31)
START = date(2027, 1, 1)


def restart(meter):
    return AIUsage.load(json.loads(json.dumps(meter.dump(), allow_nan=False)))


def test_one_attempt_per_job_and_local_day():
    meter = AIUsage.load(None)
    opts = {"ai_monthly_calls": 2}
    assert meter.reserve(END, "forecast", opts)
    meter = restart(meter)
    assert not meter.reserve(END, "forecast", {**opts, "ai_task": "ai_task.changed"})
    assert meter.reserve(END, "review", opts)
    meter = restart(meter)
    assert not meter.reserve(END, "review", {})
    assert meter.status(END, opts)["remaining_calls"] == 0
    assert meter.status(END, opts)["calls"] == 2
    assert meter.status(END, opts)["estimated_cost"] is None
    assert meter.status(START, opts)["remaining_calls"] == 2
    assert meter.status(START, opts)["calls"] == 0
    assert meter.reserve(START, "forecast", opts)
    assert not meter.reserve(END, "review", opts)
    assert meter.status(START, opts)["total_calls"] == 3
    assert meter.status(START, opts)["total_estimated_cost"] is None


def test_currency_limit_does_not_reprice_previous_calls():
    opts = {"ai_budget": 0.30, "ai_call_cost": 0.10}
    meter = AIUsage()
    assert meter.status(END, opts)["remaining_calls"] == 3
    assert meter.reserve(END, "forecast", opts)
    opts["ai_call_cost"] = 0.20
    assert restart(meter).status(END, opts)["remaining_calls"] == 1
    assert meter.reserve(END, "review", opts)
    assert meter.status(END, opts)["estimated_cost"] == 0.30
    assert meter.status(END, opts)["blocked_reason"]
    assert meter.reserve(START, "review", opts)
    assert not meter.reserve(START, "forecast", opts)
    assert restart(meter).status(START, opts)["total_estimated_cost"] == 0.50


def test_free_calls_still_count_and_cannot_contradict_a_price():
    meter = AIUsage()
    opts = {"ai_monthly_calls": 1, "ai_free": True}
    assert not meter.reserve(END, "review", {**opts, "ai_call_cost": 0.2})
    assert meter.reserve(END, "forecast", opts)
    assert not meter.reserve(END, "review", opts)
    assert restart(meter).status(END, opts)["estimated_cost"] == 0.0
    assert restart(meter).status(END, opts)["total_estimated_cost"] == 0.0


def test_unknown_price_cannot_bypass_a_spending_limit():
    meter = AIUsage()
    assert meter.status(END, {})["remaining_calls"] == 31
    assert not meter.reserve(END, "review", {"ai_budget": 1})
    assert meter.reserve(END, "forecast", {})
    opts = {"ai_budget": 1, "ai_call_cost": 0.10}
    assert not restart(meter).reserve(END, "review", opts)
    assert meter.reserve(START, "review", opts)
    assert meter.status(START, opts)["estimated_cost"] == 0.10
    assert meter.status(START, opts)["total_estimated_cost"] is None


def test_reference_window_spans_months_and_does_not_count_today():
    meter = AIUsage()
    assert meter.window_cost(START, 2) is None
    assert meter.reserve(END, "review", {"ai_call_cost": 0.12})
    assert meter.reserve(END, "forecast", {"ai_call_cost": 0.28})
    assert meter.reserve(START, "review", {})
    meter = restart(meter)
    assert meter.window_cost(START, 2) == 0.4
    assert meter.window_cost(START + timedelta(days=1), 2) is None


def test_window_bounds_and_lifetime_totals():
    meter = AIUsage()
    opts = {"ai_monthly_calls": 100, "ai_call_cost": 0.1}
    for day in range(120):
        today = START + timedelta(days=day)
        assert meter.reserve(today, "review", opts)
        assert meter.reserve(today, "forecast", opts)
    meter = restart(meter)
    assert meter.window_cost(today, 93) == 18.6
    assert meter.comparison_cost(today, 93) == 18.6
    assert meter.window_cost(today, 94) is None
    assert meter.status(today, opts)["total_calls"] == 240
    assert meter.status(today, opts)["total_estimated_cost"] == 24
    assert meter.reserve(today + timedelta(days=1), "forecast", {"ai_free": True})
    assert meter.window_cost(today + timedelta(days=2), 1) == 0.0


def test_comparison_fees_follow_the_target_day_not_the_charge_date():
    meter = AIUsage()
    before = END - timedelta(days=1)
    assert meter.comparison_cost(START, 1) is None
    assert meter.reserve(before, "forecast", {"ai_call_cost": 0.02})
    assert meter.reserve(END, "forecast", {})
    assert meter.reserve(END, "review", {})
    assert meter.reserve(START, "review", {"ai_call_cost": 0.03})
    assert meter.reserve(START, "forecast", {})
    # Only Dec 30's forecast and Jan 1's review correspond to Dec 31.
    assert restart(meter).comparison_cost(START, 1) == 0.05
    assert meter.window_cost(START, 1) is None
    assert meter.comparison_cost(START, 2) is None
    assert meter.comparison_cost(START + timedelta(days=1), 1) is None
    assert AIUsage.load({"damaged": True}).comparison_cost(START, 1) is None
    assert meter.comparison_cost(START, 0) is None


def test_explicitly_free_attempt_is_a_real_zero_in_the_comparison():
    meter = AIUsage()
    assert meter.reserve(START, "review", {"ai_free": True})
    assert restart(meter).comparison_cost(START, 1) == 0.0


@pytest.mark.parametrize(
    "opts",
    [
        {"ai_monthly_calls": 0},
        {"ai_monthly_calls": True},
        {"ai_monthly_calls": 101},
        {"ai_monthly_calls": 1.1},
        {"ai_monthly_calls": "2"},
        {"ai_budget": -1},
        {"ai_budget": float("nan")},
        {"ai_call_cost": float("inf")},
        {"ai_call_cost": True},
        {"ai_call_cost": -1},
        {"ai_call_cost": 2, "ai_budget": 1.99},
    ],
)
def test_limits_fail_closed(opts):
    usage = AIUsage()
    assert usage.status(END, opts)["blocked_reason"]
    assert not usage.reserve(END, "forecast", opts)
    assert usage.status(END, opts)["calls"] == 0


@pytest.mark.parametrize("bad", [[], "bad", {"calls": -1}, {"month": "bad"}])
def test_damaged_records_do_not_reopen_the_allowance(bad):
    meter = restart(AIUsage.load(bad))
    assert meter.status(END, {})["blocked_reason"]
    assert not meter.reserve(END, "forecast", {})
