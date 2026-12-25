# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the learning guide says about the first days."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.hecs.core.load import LoadModel

GUIDE = Path(__file__).parent.parent / "docs" / "how-it-learns.md"


def _guess_after(*days: float) -> float:
    """The guess for an hour after some days of so many kWh in every hour."""
    model = LoadModel()
    for kwh in days:
        model.learn_day(dict.fromkeys(range(24), kwh), {}, False)
    return model.predict(12, False, None)


def test_learn_09_the_first_days_are_what_the_guide_says() -> None:
    """The guide says a limit holds in the first days too, and the code has it."""
    text = " ".join(GUIDE.read_text(encoding="utf-8").split())
    assert "plain average" not in text
    assert "The first days count for more than later ones" in text
    assert "limit on how far one day can move the guess holds then too" in text
    # An odd first day of 3.0 kWh an hour, then a day of 0.5. A plain average is
    # 1.75, but one day takes off no more than a fifth: 3.0 x 0.8 = 2.4.
    assert _guess_after(3.0, 0.5) == pytest.approx(2.4, abs=0.001)


def test_learn_09_control_ordinary_first_days_are_averaged() -> None:
    """Two ordinary days are averaged: (1.0 + 0.9) / 2."""
    assert _guess_after(1.0, 0.9) == pytest.approx(0.95, abs=0.001)
