# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guide tells a home in Western Australia about Synergy."""

from __future__ import annotations

from pathlib import Path

GUIDE = Path(__file__).parents[2] / "docs/power-plans.md"


def _part(title: str) -> str:
    """One part of the guide, up to the next heading, on one line."""
    text = GUIDE.read_text(encoding="utf-8").split(f" {title}\n")[1]
    return " ".join(text.split("\n#")[0].split())


def test_lead_125_the_guide_gives_the_buyback_price_that_is_filled_in() -> None:
    """Synergy pays 10 cents from 15:00 to 21:00 and 2 cents at other times."""
    synergy = _part("Western Australia: Synergy")
    assert "10 cents from 15:00 to 21:00 and 2 cents at other times" in synergy


def test_lead_125_the_guide_says_where_the_cheapest_synergy_plan_is_shown() -> None:
    """The part on Western Australia leads to the comparison and its limits."""
    synergy = _part("Western Australia: Synergy")
    assert "HECS compares all three by itself" in synergy
    assert "**Cheapest power plan**" in synergy
    assert "**Costs** tab" in synergy
    assert "`hecs.compare_plans`" in synergy
    assert "one full day" in synergy
    assert "not a promise of your next bill" in synergy


def test_lead_125_the_guide_explains_the_days_behind_the_answer() -> None:
    """The sensor's note and its number of days are explained where it is."""
    compare = _part("Would another plan be cheaper?")
    assert "`waiting_note`" in compare
    assert "`days_compared`" in compare
