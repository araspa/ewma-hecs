# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit batch ai4_a: the monthly count of AI requests when its record is damaged."""

import json
from datetime import date
from typing import Any

import pytest

from custom_components.hecs.core.ai_usage import AIUsage

TODAY = date(2026, 6, 10)


@pytest.mark.parametrize(
    ("saved", "calls", "total", "blocked"),
    [
        pytest.param("damaged", None, None, True, id="not_a_record"),
        pytest.param({"damaged": True}, None, None, True, id="damaged_before"),
        pytest.param(
            {
                "prior_calls": 4,
                "prior_cost": 0.4,
                "receipts": {"2026-06-09/forecast": -1},
            },
            None,
            None,
            True,
            id="bad_receipt",
        ),
        # Controls: no record yet is a real zero. A good record is counted by hand:
        # one request in May and two in June, on top of four older ones.
        pytest.param(None, 0, 0, False, id="new"),
        pytest.param(
            {
                "prior_calls": 4,
                "prior_cost": 0.4,
                "receipts": {
                    "2026-05-31/forecast": 0.1,
                    "2026-06-08/forecast": 0.1,
                    "2026-06-09/review": 0.1,
                },
            },
            2,
            7,
            False,
            id="good",
        ),
    ],
)
def test_lead_109_a_damaged_request_count_is_unknown(
    saved: Any, calls: int | None, total: int | None, blocked: bool
) -> None:
    """A count that could not be read is unknown, never 0 of the limit."""
    usage = AIUsage.load(saved)
    # The same must hold after the next save and start.
    for meter in (usage, AIUsage.load(json.loads(json.dumps(usage.dump())))):
        status = meter.status(TODAY, {"ai_monthly_calls": 31, "ai_call_cost": 0.1})
        assert status["calls"] == calls
        assert status["total_calls"] == total
        assert status["call_limit"] == 31
        assert bool(status["blocked_reason"]) is blocked
        # An unknown count never opens the allowance: 31 - 0 and 31 - 2 by hand.
        assert status["remaining_calls"] == (0 if calls is None else 31 - calls)
        assert meter.reserve(TODAY, "review", {}) is not blocked
