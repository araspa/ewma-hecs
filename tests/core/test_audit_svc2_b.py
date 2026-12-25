# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A replay of the last weeks can be told to stop."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.core import replay as replay_module
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.replay import replay

from .test_replay import NIGHT, SPEC, perth, plain_rows


# Eight days, all planned one by one. A stop during a day lets that day end.
# With hour 13 of the fifth day gone, 4 and 3 days are left in two runs: a stop in
# the fourth ends the first run, and the second one must not start.
@pytest.mark.parametrize(
    ("stop_at", "gap", "days"),
    [
        (0, False, 8),  # control: nobody stops it
        (0, True, 7),  # control
        (1, False, 1),
        (5, False, 5),
        (4, True, 4),
    ],
)
def test_lead_108_a_stop_ends_the_replay(
    monkeypatch: pytest.MonkeyPatch, stop_at: int, gap: bool, days: int
) -> None:
    """A replay told to stop plans no further day and gives no half answer."""
    rows = plain_rows(8)
    if gap:
        del rows[4 * 24 + 13]
    whole = replay(rows, NIGHT, perth, SPEC, Limits())
    plan_day = replay_module.plan_battery
    planned = 0

    def spy(*args: Any, **kwargs: Any) -> Any:
        nonlocal planned
        planned += 1
        return plan_day(*args, **kwargs)

    monkeypatch.setattr(replay_module, "plan_battery", spy)
    found = replay(
        rows,
        NIGHT,
        perth,
        SPEC,
        Limits(),
        stopped=lambda: 0 < stop_at <= planned,
    )
    assert planned == days
    assert whole is not None
    assert found == (None if stop_at else whole)
