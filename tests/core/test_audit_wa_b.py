# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guides say about Find my plan in Western Australia."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[2] / "docs"


def _flat(name: str) -> str:
    """One guide on one line."""
    return " ".join((DOCS / name).read_text(encoding="utf-8").split())


def test_lead_125_the_guides_say_what_find_my_plan_does_in_perth() -> None:
    """Both guides lead a home on Perth time to the Synergy plans."""
    plans = _flat("power-plans.md")
    assert "**Find my plan** shows the [three Synergy plans]" in plans
    assert "On Perth time you get the three Synergy plans here" in _flat("wizard.md")


def test_lead_125_the_guides_say_the_prices_may_not_fit_every_home() -> None:
    """Regional Western Australia can have another company with other prices."""
    for name in ("power-plans.md", "wizard.md"):
        text = _flat(name)
        assert "regional Western Australia" in text
        assert "In the Northern Territory, type the prices from your bill" in text
