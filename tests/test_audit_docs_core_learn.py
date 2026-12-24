# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the learning guide says about the first days."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.hecs.core.load import LoadModel

GUIDE = Path(__file__).parent.parent / "docs" / "how-it-learns.md"


def _second_day(first: float, second: float) -> float:
    model = LoadModel()
    for kwh in (first, second):
        model.learn_day(dict.fromkeys(range(24), kwh), {}, False)
    return model.predict(12, False, None)


def test_learn_09_the_first_days_are_what_the_guide_says() -> None:
    """If the guide promises a plain average of the first days, the code gives one."""
    if "first days are a plain average" not in GUIDE.read_text(encoding="utf-8"):
        return  # the guide was corrected, which is one way to fix this
    # An odd first day of 3.0 kWh an hour, then 0.5. Plain average: (3 + 0.5) / 2.
    assert _second_day(3.0, 0.5) == pytest.approx(1.75, abs=0.01)


def test_learn_09_control_ordinary_first_days_are_averaged() -> None:
    """Two ordinary days are averaged: (1.0 + 0.9) / 2."""
    assert _second_day(1.0, 0.9) == pytest.approx(0.95, abs=0.001)
