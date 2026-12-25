# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Early leavings, a clock that was ahead, fair scores and a late battery test."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from custom_components.hecs.core.carcare import DepartLearner

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)  # a Monday


@pytest.mark.parametrize(
    ("leaves", "ready"),
    [
        # 04:05 less 15 minutes is 03:50. 04:12 gives 03:57, rounded down to 03:55.
        pytest.param(time(4, 0), time(3, 45), id="0400"),
        pytest.param(time(4, 5), time(3, 50), id="0405"),
        pytest.param(time(4, 12), time(3, 55), id="0412"),
        pytest.param(time(4, 15), time(4, 0), id="0415_control"),
        pytest.param(time(7, 30), time(7, 15), id="0730_control"),
    ],
)
def test_gapcar_02_ready_fifteen_minutes_before_an_early_leaving(
    leaves: time, ready: time
) -> None:
    """A car that leaves just after 04:00 is ready 15 minutes before too."""
    learner = DepartLearner()
    for week in range(3):
        away = datetime.combine(NOW.date() + timedelta(weeks=week), leaves)
        learner.update(away - timedelta(hours=9), True)
        learner.update(away, False)
    assert learner.usual(0) == ready
