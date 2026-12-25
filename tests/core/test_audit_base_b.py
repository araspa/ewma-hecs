# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the hours that the always-on use is learned from are a value."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from custom_components.hecs.core.baseload import Baseload

DAY = date(2026, 3, 4)
# One made-up day, kW by hour of the day.
USE = [
    *(1.5, 0.9, 0.6, 0.7, 0.8, 2.0, 2.1, 2.2),
    *(1.9, 0.5, 0.3, 0.4, 0.45, 1.1, 1.2, 1.3),
    *(2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.0),
]


@pytest.mark.parametrize(
    ("chosen", "night"),
    [
        # Control. 01:00 to 05:00 holds 0.6 0.7 0.8 0.9
        pytest.param({}, 0.7, id="control_nothing_chosen"),
        # 09:00 to 13:00 holds 0.3 0.4 0.45 0.5
        pytest.param({"night_hours": (9, 10, 11, 12)}, 0.4, id="09_to_13"),
        # 00:00 to 03:00 holds 0.6 0.9 1.5
        pytest.param({"night_hours": (0, 1, 2)}, 0.9, id="00_to_03"),
    ],
)
def test_lead_117_the_second_lowest_of_the_chosen_hours(
    chosen: dict[str, Any], night: float
) -> None:
    """Only the chosen hours count, before and after a restart."""
    base = Baseload(**chosen)
    for hour, kw in enumerate(USE):
        base.add(DAY, hour, kw)
    again = Baseload(**chosen)
    again.load(base.dump())
    assert again.hours == base.hours
    base.close(DAY)
    again.close(DAY)
    assert base.nights == {DAY: night}
    assert again.nights == {DAY: night}
