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
